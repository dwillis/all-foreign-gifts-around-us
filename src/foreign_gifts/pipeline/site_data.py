"""Write the JSON files the static site in site/ loads.

  gifts.json    every gift, as a field list plus one array per row
  summary.json  headline counts, reporting thresholds and administration dates
  unusual.json  gifts worth a second look, each with the reasons it was picked
  presidents.json  what the Presidents page needs to compare terms fairly
"""

import csv
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import sqlite_utils

from foreign_gifts.pipeline.anonymize import anonymous_employee
from foreign_gifts.pipeline.standardize import DOLLAR_YEAR, REFERENCE_DIR

# site field -> database column
FIELDS = {
    "id": "id",
    "sources": "sources",
    "date": "received",
    "year": "year",
    "value": "estimated_value",
    "gift": "gift_description",
    "type": "gift_type",
    "otherTypes": "other_types",
    "kind": "gift_kind",
    "country": "donor_country_std",
    "region": "donor_region",
    "donorType": "donor_type",
    "donor": "donor_name_std",
    "donorPrinted": "foreign_donor",
    "recipient": "recipient_name_std",
    "group": "recipient_group",
    "recipientPrinted": "name_and_title",
    "outcome": "disposition_category",
    "outcomePrinted": "disposition",
    "president": "administration",
    "termYear": "term_year",
    "family": "first_family",
    "value2024": "value_2024",
}

# Presidents are compared on gifts worth at least this much in DOLLAR_YEAR dollars. It sits
# just above every legal reporting threshold since 2005 once those are adjusted for inflation,
# so any gift that counts for one president had to be reported under all of them.
COMPARISON_FLOOR = 510

PICK = "Hand-picked"
LLM = "Model-flagged"
PRICEY = "Priciest of its kind"
FIREARM = "Firearm"
ENDING = "Odd ending"
ONLY = "Country's only gift"
REPEAT = "Given more than once"

OUTLIER_Z = 2.75
MIN_TYPE_SIZE = 20
REPEAT_MIN_VALUE = 2000
DESTROYED_MIN_VALUE = 2500

_FIREARM = re.compile(
    r"\b(rifles?|pistols?|(shot|machine)[- ]?guns?|submachine|revolvers?|muskets?|fire ?arms?|ak[-– ]?47|kalashnikov)\b",
    re.IGNORECASE,
)
_ODD_ENDING = re.compile(r"returned to his|fish and wildlife|yeshiva|cashier|wine cellar|residence cellar", re.IGNORECASE)


def _plain(text: str) -> str:
    return re.sub(r"[“”‘’″′\"']+", "'", text or "").lower()


def _reference(name: str) -> list[dict]:
    with open(REFERENCE_DIR / f"{name}.csv", newline="") as f:
        return list(csv.DictReader(f))


def find_unusual(rows: list[dict]) -> list[dict]:
    """Return {"id", "reasons": [[tag, why], ...]}, most reasons first."""
    reasons: dict[int, list[tuple[str, str]]] = defaultdict(list)
    tangible = [r for r in rows if r["gift_kind"] == "tangible"]

    picks = [(_plain(p["contains"]), p["why"]) for p in _reference("unusual_picks")]
    for row in rows:
        text = _plain(row["gift_description"])
        why = next((why for contains, why in picks if contains in text), None)
        if why:
            reasons[row["id"]].append((PICK, why))
        if (row["unusual_score"] or 0) >= 4:
            reasons[row["id"]].append((LLM, row["unusual_reason"]))

    by_type = defaultdict(list)
    for row in tangible:
        if row["estimated_value"]:
            by_type[row["gift_type"]].append(row)
    for gift_type, group in by_type.items():
        if len(group) < MIN_TYPE_SIZE:
            continue
        logs = [math.log(r["estimated_value"]) for r in group]
        mean, spread = statistics.mean(logs), statistics.pstdev(logs) or 1
        typical = statistics.median(r["estimated_value"] for r in group)
        for row, log in zip(group, logs):
            if (log - mean) / spread >= OUTLIER_Z:
                times = row["estimated_value"] / typical
                reasons[row["id"]].append((PRICEY, f"{times:,.0f} times the typical value in “{gift_type}”"))

    for row in tangible:
        if _FIREARM.search(row["gift_description"]) and not re.search(
            r"\b(depict|painting|statue|model|miniature)", row["gift_description"], re.IGNORECASE
        ):
            reasons[row["id"]].append((FIREARM, "A gun, or a replica of one"))
        if row["disposition_category"] == "Lost or damaged" or _ODD_ENDING.search(row["disposition"]):
            reasons[row["id"]].append((ENDING, row["disposition"]))
        elif row["disposition_category"] == "Destroyed" and (row["estimated_value"] or 0) >= DESTROYED_MIN_VALUE:
            reasons[row["id"]].append((ENDING, "Destroyed, despite the price"))

    per_country = Counter(r["donor_country_std"] for r in rows if r["donor_country_std"])
    for row in tangible:
        if per_country[row["donor_country_std"]] == 1:
            reasons[row["id"]].append((ONLY, f"The only gift on record from {row['donor_country_std']}"))

    same = defaultdict(list)
    for row in tangible:
        if (row["estimated_value"] or 0) >= REPEAT_MIN_VALUE and len(row["gift_description"]) > 40:
            same[(_plain(row["gift_description"]).strip(" ."), row["donor_country_std"])].append(row)
    for group in same.values():
        if len({r["recipient_name_std"] for r in group}) > 1:
            # One entry stands for the whole set.
            row = max(group, key=lambda r: r["estimated_value"])
            reasons[row["id"]].append((REPEAT, f"{len(group)} gifts were reported with this same description"))
            for other in group:
                if other is not row:
                    reasons.pop(other["id"], None)

    weight = {PICK: 3, LLM: 3, PRICEY: 2, REPEAT: 2, ENDING: 1.5, FIREARM: 1, ONLY: 1}
    ranked = sorted(reasons.items(), key=lambda item: (-sum(weight[tag] for tag, _ in item[1]), item[0]))
    return [{"id": gift_id, "reasons": [list(r) for r in found]} for gift_id, found in ranked]


def _years(text: str) -> list[int]:
    """"1-3" -> [1, 2, 3]"""
    first, _, last = text.partition("-")
    return list(range(int(first), int(last or first) + 1)) if text else []


def presidents_data(rows: list[dict]) -> dict:
    terms = _reference("administrations")
    members = _reference("first_families")
    names = {m["name"] for m in members}
    presidents = []
    for i, term in enumerate(terms):
        end = terms[i + 1]["start"] if i + 1 < len(terms) else None
        if not any(r["first_family"] and r["received"] >= term["start"] and (not end or r["received"] < end) for r in rows):
            continue  # nothing reported yet
        presidents.append(
            {
                "name": term["president"],
                "start": term["start"],
                "end": end,
                "fullYears": _years(term["full_years"]),
                "note": term["coverage_note"],
                "family": {m["name"]: m["relation"] for m in members if m["president"] in ("", term["president"])},
            }
        )
    return {
        "floor": COMPARISON_FLOOR,
        "dollarYear": DOLLAR_YEAR,
        "undated": sum(not r["term_year"] and bool(names & set(r["recipient_name_std"].split("; "))) for r in rows),
        "presidents": presidents,
    }


def build_site_data(db_path: str = "data/gifts.db", output_dir: str = "site/data") -> str:
    everything = list(sqlite_utils.Database(db_path)["gifts"].rows)
    # A gift printed in two notices is shown, and counted, once.
    rows = [r for r in everything if not r["duplicate_of"]]
    for row in rows:
        # The pipeline blanks these donors on purpose, so don't print them here either.
        if anonymous_employee(row) and "7342" not in row["foreign_donor"]:
            row["foreign_donor"] = ""
        row["sources"] = [
            [ref["source_document"], ref["source_url"], ref["source_page"]]
            for ref in [row, *json.loads(row["additional_sources"])]
        ]
    rows.sort(key=lambda r: (r["received"] or "", r["id"]), reverse=True)

    years = [r["year"] for r in rows if r["year"]]
    summary = {
        "gifts": len(rows),
        "records": len(everything),
        "duplicates": len(everything) - len(rows),
        "firstYear": min(years),
        "lastYear": max(years),
        "totalValue": round(sum(r["estimated_value"] or 0 for r in rows)),
        "countries": len({r["donor_country_std"] for r in rows} - {""}),
        "undated": len(rows) - len(years),
        "classifiedByLLM": sum(r["classified_by"] == "llm" for r in rows),
        "thresholds": [[int(t["start_year"]), int(t["minimal_value"])] for t in _reference("thresholds")],
        "presidents": [[a["start"], a["president"]] for a in _reference("administrations")],
    }

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = {
        "gifts.json": {"fields": list(FIELDS), "rows": [[r[column] for column in FIELDS.values()] for r in rows]},
        "summary.json": summary,
        "unusual.json": find_unusual(rows),
        "presidents.json": presidents_data(rows),
    }
    for name, content in files.items():
        (out / name).write_text(json.dumps(content, ensure_ascii=False, separators=(",", ":")))
    return str(out)
