"""Reconcile repeated reports while preserving individual rows in each notice."""

import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

import click

from foreign_gifts.pipeline.corrections import CORRECTIONS, apply_corrections, check_notices
from foreign_gifts.pipeline.pdfs import DEFAULT_METADATA

SOURCE_FIELDS = ("source_document", "source_url", "source_page")
REVIEWED_MERGES = json.loads(Path(__file__).with_name("reviewed_merges.json").read_text())


def _normalize(text: str) -> str:
    # Preserve numbers and units (a 1.5-inch item differs from a 15-inch one).
    text = unicodedata.normalize("NFKC", text.casefold())
    text = re.sub(r"(?<=\w)['’](?=\w)", "", text)
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", text)
    return re.sub(r"[^\w.]+", " ", text).strip()


def _match_key(row: dict) -> tuple | None:
    name, description, donor = (
        _normalize(row.get(field) or "") for field in ("name_and_title", "gift_description", "foreign_donor")
    )
    received = row.get("received") or ""
    if not (name and description and donor and re.fullmatch(r"\d{4}-\d{2}-\d{2}", received)):
        return None
    if name in ("an agency employee", "agency employee") or "7342" in name:
        return None
    if {name, description, donor} & {"unknown", "n a", "anonymous", "withheld"}:
        return None
    try:
        date.fromisoformat(received)
        amount = Decimal(str(row.get("estimated_value")).strip().removeprefix("$").replace(",", ""))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite():
        return None
    if "7342" in donor:
        # A named recipient may have the same gift reprinted with a redacted
        # donor. Require literal agreement on the parties and item in that case.
        return row["name_and_title"], row["gift_description"], received, amount, row["foreign_donor"]
    return name, description, received, amount, donor


def _merge(existing: dict, item: dict) -> None:
    dispositions = item.get("disposition", [])
    for value in dispositions if isinstance(dispositions, list) else [dispositions]:
        if value not in existing["disposition"]:
            existing["disposition"].append(value)

    primary = {k: existing.get(k) for k in SOURCE_FIELDS}
    source = {k: item.get(k) for k in SOURCE_FIELDS}
    for reference in [source, *item.get("additional_sources", [])]:
        if reference["source_document"] and reference != primary and reference not in existing["additional_sources"]:
            existing["additional_sources"].append(reference)


def _reviewed_merges(rows: list[dict]) -> list[dict]:
    """Apply the specific PDF comparisons in docs/duplicate-review.md."""
    pages = defaultdict(list)
    for index, row in enumerate(rows):
        pages[row.get("source_document"), row.get("source_page")].append(index)

    def matches(source, rule):
        page = source["source_document"], source["source_page"]
        return [
            i for i in pages.get(page, ())
            if rows[i].get("received") == rule["received"]
            and rows[i].get("estimated_value") == rule["estimated_value"]
            and all(_normalize(rows[i].get(k) or "") == _normalize(source[k])
                    for k in ("name_and_title", "gift_description", "foreign_donor"))
        ]

    used = set()
    removed = set()
    documents = {doc for doc, _ in pages}
    for rule in REVIEWED_MERGES:
        primary, repeat = rule["primary"], rule["repeat"]
        if primary["source_document"] == repeat["source_document"]:
            raise ValueError("Reviewed merges must span two different notices")
        if not {primary["source_document"], repeat["source_document"]} <= documents:
            continue
        left, right = matches(primary, rule), matches(repeat, rule)
        if not left or not right:
            click.echo(f"Skipped reviewed merge for {primary['gift_description']!r}. Check the source rows.", err=True)
            continue
        if len(left) != 1 or len(right) != 1 or used.intersection(left + right):
            raise click.ClickException(f"Ambiguous reviewed merge for {primary['gift_description']!r}")
        keep, other = left[0], right[0]
        # An automatic match may already include another row from the same notice.
        sources = [{ref["source_document"] for ref in [r, *r["additional_sources"]]}
                   for r in (rows[keep], rows[other])]
        if sources[0] & sources[1]:
            raise click.ClickException(f"Overlapping sources for {primary['gift_description']!r}")
        used.update((keep, other))
        _merge(rows[keep], rows[other])
        if "corrected_description" in rule:
            rows[keep]["gift_description"] = rule["corrected_description"]
        removed.add(other)
    return [row for i, row in enumerate(rows) if i not in removed]


def combine_json_files(directory: str, metadata_path: str = DEFAULT_METADATA) -> list[dict]:
    root = Path(directory)
    documents = defaultdict(list)
    for partial in root.glob("*.json.partial"):
        document = partial.name.removesuffix(".json.partial")
        if document not in CORRECTIONS:
            raise click.ClickException(f"Incomplete extraction {partial}. Run extract again before combining.")
        documents.setdefault(document, [])

    for path in sorted(root.glob("*.json")):
        # Even a truncated obsolete correction cache is superseded by the rules.
        rows = [] if path.stem in CORRECTIONS else json.loads(path.read_text())
        if not rows:  # Prose corrections may have been cached as empty lists.
            documents.setdefault(path.stem, [])
        for row in rows:
            documents[row.get("source_document") or path.stem].append(row)
    check_notices(metadata_path, set(documents))

    combined = []
    seen = {}
    for document, rows in documents.items():
        if document in CORRECTIONS:
            if CORRECTIONS[document]["target"] not in documents:
                raise click.ClickException(f"Missing original notice for correction {document}")
            continue

        occurrences = Counter()
        for item in apply_corrections(document, rows):
            key = _match_key(item)
            # Match the nth occurrence only to the nth occurrence in another
            # document. Two identical rows in one PDF remain two gifts.
            occurrences[key] += 1
            slot = key, occurrences[key]
            if key is not None and slot in seen:
                record = seen[slot]
            else:
                record = {**item, "disposition": [], "additional_sources": []}
                combined.append(record)
                if key is not None:
                    seen[slot] = record
            _merge(record, item)
    return _reviewed_merges(combined)


def combine(
    input_dir: str = "data/interim/extracted",
    output_path: str = "data/interim/combined.json",
    metadata_path: str = DEFAULT_METADATA,
) -> str:
    combined = combine_json_files(input_dir, metadata_path)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(combined, indent=2))
    return str(out)
