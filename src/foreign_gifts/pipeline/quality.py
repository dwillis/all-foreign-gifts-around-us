"""Compare snapshots and flag possible cross-notice duplicates for review."""

import json
from collections import Counter, defaultdict
from datetime import date
from itertools import combinations

from foreign_gifts.pipeline.anonymize import anonymous_employee, is_withheld
from foreign_gifts.pipeline.combine import _normalize
from foreign_gifts.pipeline.corrections import CORRECTIONS


def _invalid_date(text: str) -> bool:
    if not text:
        return False
    try:
        # Partial dates retain their original precision in the published data.
        padded = text + {4: "-01-01", 7: "-01", 10: ""}[len(text)]
        return date.fromisoformat(padded).isoformat() != padded
    except (KeyError, ValueError):
        return True


def _issues(rows: list[dict]) -> dict[str, list[int]]:
    issues = {"invalid_dates": [], "missing_donor_details": [], "missing_recipient_details": []}
    for row in rows:
        if _invalid_date(row["received"]):
            issues["invalid_dates"].append(row["id"])
        for kind, source, fields in (
            ("donor", "foreign_donor", ("donor_name", "donor_title", "donor_country")),
            ("recipient", "name_and_title", ("recipient_name", "recipient_title")),
        ):
            text = row[source] or ""
            if not text.strip() or is_withheld(text) or (kind == "donor" and anonymous_employee(row)):
                continue
            if not any((row[field] or "").strip() for field in fields):
                issues[f"missing_{kind}_details"].append(row["id"])
    return issues


def summarize(rows: list[dict], *, issues: dict[str, list[int]] | None = None) -> dict:
    if issues is None:
        issues = _issues(rows)
    documents = Counter()
    for row in rows:
        refs = row["additional_sources"] or []
        if isinstance(refs, str):  # SQLite stores the list as JSON text.
            refs = json.loads(refs)
        documents.update({r["source_document"] for r in [row, *refs] if r["source_document"]})
    return {
        "records": len(rows),
        "by_gift_type": dict(Counter(row.get("gift_type") or "unclassified" for row in rows)),
        "value_usd": round(sum(row["estimated_value"] or 0 for row in rows), 2),
        "missing_dates": sum(not row["received"] for row in rows),
        "missing_values": sum(row["estimated_value"] is None for row in rows),
        "missing_donor_countries": sum(not row["donor_country"] for row in rows),
        **{name: len(ids) for name, ids in issues.items()},
        "by_year": dict(sorted(Counter((row["received"] or "")[:4] or "unknown" for row in rows).items())),
        "by_document": dict(sorted(documents.items())),
    }


def _candidates(rows: list[dict]) -> list[list[int]]:
    # Looser than an automatic match: same dated item and amount but differing
    # recipient/donor labels, or the same parties with differing descriptions.
    groups = defaultdict(list)
    for row in rows:
        if not row["received"] or row["estimated_value"] is None:
            continue
        key = row["received"], row["estimated_value"]
        groups[key, _normalize(row["gift_description"])].append(row)
        groups[key, _normalize(row["name_and_title"]), _normalize(row["foreign_donor"])].append(row)
    pairs = {
        tuple(sorted((left["id"], right["id"])))
        for group in groups.values()
        for left, right in combinations(group, 2)
        if left["source_document"] != right["source_document"]
    }
    return [list(pair) for pair in sorted(pairs)]


def compare(previous: list[dict], current: list[dict]) -> dict:
    issues = _issues(current)
    before, after = summarize(previous), summarize(current, issues=issues)
    # A newer notice can hide losses from an older one in the overall total.
    changes = {}
    for field in ("by_year", "by_document"):
        changes[field] = {
            key: after[field].get(key, 0) - before[field].get(key, 0)
            for key in sorted(before[field].keys() | after[field].keys())
            if before[field].get(key) != after[field].get(key)
        }
    citations = Counter(
        ref["source_document"] for row in current for ref in row["additional_sources"]
        if ref["source_document"] in CORRECTIONS
    )
    return {
        "previous": before,
        "current": after,
        "changes": {
            "records": after["records"] - before["records"],
            "value_usd": round(after["value_usd"] - before["value_usd"], 2),
            **changes,
        },
        "issue_ids": issues,
        "removed_years": sorted(before["by_year"].keys() - after["by_year"].keys() - {"unknown"}),
        "removed_documents": sorted(before["by_document"].keys() - after["by_document"].keys()),
        "corrected_records_by_notice": dict(citations),
        "possible_duplicate_ids": _candidates(current),
    }
