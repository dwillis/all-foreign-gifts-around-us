"""Add canonical, filterable columns to gift rows using the lookup tables in data/reference/.

Deterministic and LLM-free. The printed text and the LLM-parsed columns are left
alone; everything here is an extra column. To fix a wrong grouping, edit the CSV
and re-run `gifts pipeline build-db`; no code change is needed.

The pattern files (organizations, recipient_groups, dispositions) hold
case-insensitive regular expressions, tried top to bottom; the first match wins.
"""

import csv
import re
from collections import Counter
from pathlib import Path

from foreign_gifts.normalization import gift_type
from foreign_gifts.pipeline.anonymize import anonymous_employee, is_withheld

REFERENCE_DIR = Path(__file__).resolve().parents[3] / "data" / "reference"

# value_2024 is in this year's dollars.
DOLLAR_YEAR = 2024

ANONYMOUS_RECIPIENT = "Unnamed employee"

# "5 U.S.C. 7342(f)(4)" is the law that lets intelligence agencies withhold a donor's identity.
WITHHELD = re.compile(r"7342")
# A country's mission to the UN is that country, not the UN.
NATIONAL_MISSION = re.compile(r"Mission of|Nations Mission")

STANDARD_COLUMNS = {
    "year": int,
    "date_precision": str,
    "administration": str,
    "term_year": int,
    "first_family": str,
    "value_2024": float,
    "gift_kind": str,
    "donor_type": str,
    "donor_country_std": str,
    "donor_iso3": str,
    "donor_region": str,
    "donor_name_std": str,
    "recipient_name_std": str,
    "recipient_group": str,
    "disposition_category": str,
    "duplicate_of": int,
}


def _straighten(text: str | None) -> str:
    return (text or "").replace("’", "'").replace("‘", "'").strip()


def _read(directory: Path, name: str) -> list[dict]:
    with open(directory / f"{name}.csv", newline="") as f:
        return list(csv.DictReader(f))


def load_cpi(directory: str | Path = REFERENCE_DIR) -> dict[int, float]:
    return {int(r["year"]): float(r["cpi"]) for r in _read(Path(directory), "cpi")}


def is_travel(description: str | None) -> bool:
    return gift_type(description or "") == "travel"


class Standardizer:
    def __init__(self, reference_dir: str | Path = REFERENCE_DIR):
        directory = Path(reference_dir)
        self.countries = {_straighten(r["alias"]): r for r in _read(directory, "countries")}
        # Longest first, so "Republic of South Korea" is tried before "Korea".
        aliases = sorted((a for a, r in self.countries.items() if r["country"]), key=len, reverse=True)
        self._country_in_text = re.compile(r"\b(" + "|".join(map(re.escape, aliases)) + r")(?!\w)")
        self.people = {
            (r["role"], r["country"], _straighten(r["alias"])): r["name"] for r in _read(directory, "people")
        }
        self.organizations = self._patterns(directory, "organizations", "organization")
        self.recipient_groups = self._patterns(directory, "recipient_groups", "group")
        self.dispositions = self._patterns(directory, "dispositions", "category")
        self.administrations = [(r["start"], r["president"]) for r in _read(directory, "administrations")]
        self.cpi = load_cpi(directory)
        # president -> name -> "core", or "staff" for relatives who also worked in the White House.
        # Rows with no president ("First Family") apply to whoever is in office.
        self.families: dict[str, dict[str, str]] = {president: {} for _, president in self.administrations}
        for r in _read(directory, "first_families"):
            for president in [r["president"]] if r["president"] else self.families:
                self.families[president][r["name"]] = "staff" if r["staff"] else "core"
        self.unmatched_countries: Counter = Counter()

    @staticmethod
    def _patterns(directory: Path, name: str, value: str) -> list[tuple[re.Pattern, str]]:
        return [(re.compile(r["pattern"], re.IGNORECASE), r[value]) for r in _read(directory, name)]

    @staticmethod
    def _first_match(patterns, text: str) -> str:
        return next((value for pattern, value in patterns if pattern.search(text)), "")

    def _donor(self, row: dict) -> dict:
        printed = _straighten(row.get("foreign_donor"))
        name = row.get("donor_name") or ""
        result = {
            "donor_type": "unknown",
            "donor_country_std": "",
            "donor_iso3": "",
            "donor_region": "",
            "donor_name_std": "",
        }
        # Agency-employee donors are blanked on purpose (see anonymize.py): never fill them back in.
        if WITHHELD.search(printed) or is_withheld(printed) or anonymous_employee(row):
            return {**result, "donor_type": "withheld"}

        organization = self._first_match(self.organizations, printed) if not NATIONAL_MISSION.search(printed) else ""
        # Do not pick the first country mentioned for a joint gift.
        if ";" in (row.get("donor_country_raw") or ""):
            return {**result, "donor_name_std": name}
        raw_country = _straighten(row.get("donor_country"))
        entry = self.countries.get(raw_country)
        if raw_country and not entry:
            self.unmatched_countries[raw_country] += 1
        if organization or (entry and entry["type"] == "international"):
            return {
                **result,
                "donor_type": "international",
                "donor_name_std": organization or "European Union",
            }

        if not entry or entry["type"] == "unknown":
            # The parsed country is missing; the printed donor often still names one.
            found = self._country_in_text.search(printed)
            entry = self.countries[found.group(1)] if found else None
        if not entry:
            return {**result, "donor_name_std": "" if name == "Unknown" else name}

        country = entry["country"]
        return {
            "donor_type": "country",
            "donor_country_std": country,
            "donor_iso3": entry["iso3"],
            "donor_region": entry["region"],
            "donor_name_std": self.people.get(("donor", country, _straighten(name)), name),
        }

    def _recipient(self, row: dict, administration: str) -> dict:
        printed = _straighten(row.get("name_and_title"))
        name = row.get("recipient_name") or ""
        # 2005-08 notices print only the office; the date says who held it.
        if administration == "George W. Bush" and printed in ("President", "First Lady"):
            name = {"President": "George W. Bush", "First Lady": "Laura Bush"}[printed]
        elif name == "Unknown":
            name = ""
        name = self.people.get(("recipient", "", _straighten(name)), name)
        if not name and printed == "First Family Children":
            name = printed
        group = self._first_match(self.recipient_groups, f"{printed} | {row.get('recipient_title') or ''} | {name}")
        return {"recipient_name_std": name, "recipient_group": group}

    def _term_year(self, received: str, administration: str) -> int | None:
        """Year in office, counted from inauguration day. None if the date is too vague to say."""
        if not administration or len(received) < 7:
            return None
        start = max(start for start, _ in self.administrations if start <= received)
        if len(received) == 7 and received[5:] == start[5:7]:
            return None  # inauguration month, day unknown
        return int(received[:4]) - int(start[:4]) + (received[5:] >= start[5:])

    def _first_family(self, recipients: str, administration: str) -> str:
        family = self.families.get(administration, {})
        found = {family[name] for name in recipients.split("; ") if name in family}
        return "core" if "core" in found else "staff" if found else ""

    def _constant_dollars(self, value: float | None, year: int | None) -> float | None:
        if value is None or year not in self.cpi:
            return None
        return round(value * self.cpi[DOLLAR_YEAR] / self.cpi[year], 2)

    def standardize(self, row: dict) -> dict:
        """Return the extra columns for one gift row."""
        received = row.get("received") or ""
        year = int(received[:4]) if received[:4].isdigit() else None
        # A bare year or month sorts as its first day, so handover years need the full date.
        administration = ""
        if year and not (len(received) < 10 and any(start.startswith(received) for start, _ in self.administrations)):
            for start, president in self.administrations:
                if received >= start:
                    administration = president
        recipient = self._recipient(row, administration)
        return {
            "year": year,
            "date_precision": {10: "day", 7: "month", 4: "year"}.get(len(received), "unknown"),
            "administration": administration,
            "term_year": self._term_year(received, administration),
            "first_family": self._first_family(recipient["recipient_name_std"], administration),
            "value_2024": self._constant_dollars(row.get("estimated_value"), year),
            "gift_kind": "travel" if is_travel(row.get("gift_description")) else "tangible",
            **self._donor(row),
            **recipient,
            "disposition_category": self._first_match(
                self.dispositions, _straighten(row.get("disposition")).rstrip(".")
            ),
            "duplicate_of": None,
        }


def mark_duplicates(rows: list[dict]) -> int:
    """Point repeat listings of one gift at the first listing, via `duplicate_of`.

    Some gifts are printed in two notices, e.g. as "pending transfer" and a year
    later as "transferred". Rows without a named recipient, named donor and full
    date are never marked: two identical watches from an unnamed donor may well
    be two watches.
    """
    first: dict[tuple, int] = {}
    occurrences: Counter = Counter()
    marked = 0
    for row in rows:
        row["duplicate_of"] = None
        if not (row["recipient_name_std"] and row["donor_name_std"] and row["date_precision"] == "day"):
            continue
        key = (
            row["recipient_name_std"],
            row["donor_country_std"],
            row["donor_name_std"],
            row["received"],
            row["estimated_value"],
            re.sub(r"\W+", " ", row["gift_description"].lower()).strip(),
        )
        # Each notice may list multiple identical gifts. Match the nth
        # occurrence only to the nth occurrence in a different notice.
        if document := row.get("source_document"):
            occurrences[document, key] += 1
            key = (*key, occurrences[document, key])
        if key in first:
            row["duplicate_of"] = first[key]
            marked += 1
        else:
            first[key] = row["id"]
    return marked


def standardize_rows(rows: list[dict], standardizer: Standardizer | None = None) -> Standardizer:
    """Add the standard columns to every row in place."""
    standardizer = standardizer or Standardizer()
    for row in rows:
        row.update(standardizer.standardize(row))
    mark_duplicates(rows)
    return standardizer
