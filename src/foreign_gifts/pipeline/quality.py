"""Compare snapshots and flag possible cross-notice duplicates for review."""

import json
from collections import Counter, defaultdict
from itertools import combinations

from foreign_gifts.pipeline.combine import _normalize
from foreign_gifts.pipeline.corrections import CORRECTIONS


def summarize(rows: list[dict]) -> dict:
    documents = Counter()
    for row in rows:
        refs = row["additional_sources"] or []
        if isinstance(refs, str):  # SQLite stores the list as JSON text.
            refs = json.loads(refs)
        documents.update({r["source_document"] for r in [row, *refs] if r["source_document"]})
    return {
        "records": len(rows),
        "value_usd": round(sum(row["estimated_value"] or 0 for row in rows), 2),
        "missing_dates": sum(not row["received"] for row in rows),
        "missing_values": sum(row["estimated_value"] is None for row in rows),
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
    before, after = summarize(previous), summarize(current)
    citations = Counter(
        ref["source_document"] for row in current for ref in row["additional_sources"]
        if ref["source_document"] in CORRECTIONS
    )
    return {
        "previous": before,
        "current": after,
        "removed_years": sorted(before["by_year"].keys() - after["by_year"].keys() - {"unknown"}),
        "removed_documents": sorted(before["by_document"].keys() - after["by_document"].keys()),
        "corrected_records_by_notice": dict(citations),
        "possible_duplicate_ids": _candidates(current),
    }
