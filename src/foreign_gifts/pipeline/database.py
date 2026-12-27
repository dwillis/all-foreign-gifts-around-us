"""Build the committed gifts.db / gifts.csv / gifts.json artifacts."""

import csv
import json
import math
import sqlite3
from collections import defaultdict, deque
from contextlib import closing
from pathlib import Path

import click
import sqlite_utils

from foreign_gifts.normalization import normalize_country
from foreign_gifts.pipeline.anonymize import anonymous_employee, is_withheld
from foreign_gifts.pipeline.quality import compare
from foreign_gifts.pipeline.site import render_site
from foreign_gifts.pipeline.classify import (
    CLASSIFICATION_COLUMNS,
    DEFAULT_PATH as CLASSIFICATIONS_PATH,
    add_classifications,
    load_classifications,
)
from foreign_gifts.pipeline.standardize import STANDARD_COLUMNS, standardize_rows

FTS_COLUMNS = ["gift_description", "foreign_donor", "name_and_title", "recipient_name", "gift_type", "items"]

# A handful of notices include "gifts received in previous years" catch-up
# entries reaching back decades; the dataset is scoped to 2005 onward.
MIN_YEAR = "2005"

# As printed or parsed by the LLM; the columns added on top are in SCHEMA.
BASE_SCHEMA = {
    "id": int,
    "name_and_title": str,
    "gift_description": str,
    "received": str,
    "estimated_value": float,
    "disposition": str,
    "foreign_donor": str,
    "circumstances": str,
    "donor_name": str,
    "donor_title": str,
    "donor_country": str,
    "donor_country_raw": str,
    "recipient_name": str,
    "recipient_title": str,
    "source_document": str,
    "source_url": str,
    "source_page": int,
    "additional_sources": str,
}

SCHEMA = {**BASE_SCHEMA, **STANDARD_COLUMNS, **CLASSIFICATION_COLUMNS}


def _parse_value(raw) -> float | None:
    """Parse an estimated_value string into a float, or None if unparseable.

    Some early records recorded a range ("1000-1500") or vague phrase
    ("Unknown", "In appraisal process", "Over $500") instead of a number;
    ranges resolve to their low end, vague phrases resolve to None.
    """
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        return float(raw)

    text = raw.strip()
    lower = text.lower()
    if lower in ("unknown", "") or lower.startswith("over") or lower.startswith("in appraisal"):
        return None

    for sep in ("-", " to "):
        if sep in text:
            text = text.split(sep)[0]
            break

    try:
        return float(text.replace(",", "").replace("$", ""))
    except ValueError:
        return None


def _keep_record(record: dict) -> bool:
    """Drop records received before MIN_YEAR; keep records with an unknown date."""
    year = (record.get("received") or "")[:4]
    return not (year.isdigit() and year < MIN_YEAR)


def _build_row(record: dict, idx: int) -> dict:
    # Preserve the distinction between blank, null and "N/A" on round trips.
    exported = "id" in record and "donor_country_raw" in record
    disposition = record["disposition"] if exported else record.get("disposition") or ["N/A"]
    if isinstance(disposition, list):
        disposition = next(
            (d for d in disposition if d.strip().casefold().startswith("transferred to ")),
            next((d for d in disposition if d), disposition[0]),
        )

    donor_name = record.get("donor_name") or ""
    donor_title = record.get("donor_title") if exported else record.get("donor_title") or ""
    donor_country = record.get("donor_country_raw", record.get("donor_country")) or None

    if anonymous_employee(record) or is_withheld(record.get("foreign_donor") or ""):
        donor_name, donor_title, donor_country = "", "", None
    elif donor_name in ("Kingdom of Saudi Arabia", "Republic of Iraq"):
        donor_country, donor_name, donor_title = donor_name, donor_title, None

    return {
        "id": record["id"] if exported else idx,
        "name_and_title": record.get("name_and_title", ""),
        "gift_description": record.get("gift_description", ""),
        "received": record.get("received", ""),
        "estimated_value": _parse_value(record.get("estimated_value")),
        "disposition": disposition,
        "foreign_donor": record.get("foreign_donor", ""),
        "circumstances": record.get("circumstances", ""),
        "donor_name": donor_name,
        "donor_title": donor_title,
        "donor_country": normalize_country(donor_country, record.get("foreign_donor") or ""),
        "donor_country_raw": donor_country,
        "recipient_name": record.get("recipient_name", ""),
        "recipient_title": record.get("recipient_title", ""),
        "source_document": record.get("source_document"),
        "source_url": record.get("source_url"),
        "source_page": record.get("source_page"),
        "additional_sources": record.get("additional_sources", []),
    }


def _reuse_ids(previous: list[dict], rows: list[dict]) -> None:
    """Avoid renumbering unrelated gifts when a correction adds or removes rows."""
    def identity(row):
        return (row["source_document"], row["source_page"], row["name_and_title"],
                row["gift_description"], row["received"], row["foreign_donor"], row["estimated_value"])

    available = defaultdict(deque)
    for old in previous:
        available[identity(old)].append(old["id"])
    next_id = max((row["id"] for row in previous), default=0) + 1
    for row in rows:
        ids = available[identity(row)]
        if ids:
            row["id"] = ids.popleft()
        else:
            row["id"] = next_id
            next_id += 1
    rows.sort(key=lambda row: row["id"])


def _previous_rows(path: Path) -> list[dict]:
    """Read the baseline without creating or migrating a database during review."""
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gifts'").fetchone():
            return []
        db.row_factory = sqlite3.Row
        # A prior release can predate some columns.
        defaults = dict.fromkeys(SCHEMA)
        return [{**defaults, **row} for row in db.execute("SELECT * FROM gifts ORDER BY id")]


def _check_coverage(report: dict, allow_coverage_loss: bool) -> None:
    changes = report["changes"]
    count = report["current"]["records"]
    click.echo(f"{count:,} gifts ({changes['records']:+,}), estimated value change {changes['value_usd']:+,.2f} USD")
    for issue, ids in report["issue_ids"].items():
        if ids:
            click.echo(f"Review {issue.replace('_', ' ')} in the report ({len(ids)} affected).")
    reduced = [doc for doc, change in changes["by_document"].items() if change < 0]
    if reduced:
        click.echo(f"Fewer records citing {', '.join(reduced)}", err=True)
    if report["removed_years"]:
        click.echo(f"Lost years {', '.join(report['removed_years'])}", err=True)
    if (reduced or report["removed_years"]) and not allow_coverage_loss:
        raise click.ClickException(
            "Coverage decreased. Published files are unchanged. Review the report before using "
            "pipeline build-db --allow-coverage-loss."
        )


def build_database(
    input_path: str = "data/interim/enriched.json",
    db_path: str = "data/gifts.db",
    csv_path: str = "data/gifts.csv",
    json_path: str = "data/gifts.json",
    classifications_path: str = CLASSIFICATIONS_PATH,
    *,
    check_only: bool = False,
    allow_coverage_loss: bool = False,
) -> str:
    """Build the dataset. `input_path` can also be a previous gifts.json, to re-apply
    the lookup tables and classifications without the interim extraction files."""
    records = [r for r in json.loads(Path(input_path).read_text()) if _keep_record(r)]
    rows = [_build_row(record, idx) for idx, record in enumerate(records, start=1)]
    if not rows:
        raise click.ClickException("No publishable records. Check the extraction before rebuilding.")
    if any(not ref.get("source_document") or type(ref.get("source_page")) is not int or ref["source_page"] < 1
           for row in rows for ref in [row, *row["additional_sources"]]):
        raise click.ClickException("Missing source documents or pages. Re-run extract, combine and enrich.")
    if any(not math.isfinite(row["estimated_value"]) for row in rows if row["estimated_value"] is not None):
        raise click.ClickException("Non-finite gift value. Check estimated_value before rebuilding.")

    previous = _previous_rows(Path(db_path))
    if previous:
        _reuse_ids(previous, rows)
    # Resolve duplicate references only after assigning stable release IDs.
    standardizer = standardize_rows(rows)
    if standardizer.unmatched_countries:
        click.echo(f"Not in data/reference/countries.csv: {dict(standardizer.unmatched_countries)}")
    add_classifications(rows, load_classifications(classifications_path))
    report = compare(previous, rows)
    report_path = Path(input_path).with_suffix(".quality.json")
    if report_path.resolve() in {Path(p).resolve() for p in (db_path, csv_path, json_path)}:
        raise click.ClickException("The quality report must have a different path from all exports.")
    report_path.write_text(json.dumps(report, indent=2))
    click.echo(f"Quality report written to {report_path}")
    _check_coverage(report, allow_coverage_loss)
    # Custom builds for analysis or tests must not change the public site.
    outputs = [Path(p).resolve() for p in (db_path, csv_path, json_path)]
    release = [Path(f"data/gifts.{ext}").resolve() for ext in ("db", "csv", "json")]
    site_files = render_site(rows, Path("site")) if outputs == release else {}
    if check_only:
        return str(report_path)

    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_utils.Database(db_path)
    if "gifts" in db.table_names():
        db["gifts"].disable_fts()
        db["gifts"].drop()  # the columns may have changed since the last build
    table = db["gifts"]
    table.create(SCHEMA, pk="id")
    table.insert_all(rows, pk="id")
    table.enable_fts(FTS_COLUMNS, create_triggers=True, replace=True)
    db.vacuum()
    db.conn.close()

    for out_path in (Path(csv_path).parent, Path(json_path).parent):
        out_path.mkdir(parents=True, exist_ok=True)

    Path(json_path).write_text(json.dumps(rows, indent=2))
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(SCHEMA.keys()))
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "additional_sources": json.dumps(row["additional_sources"])})

    for path, content in site_files.items():
        path.write_text(content)
    return db_path
