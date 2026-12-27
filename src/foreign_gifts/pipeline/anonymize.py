"""Blank donor details for gifts received by anonymous agency employees."""

import json
import re
from pathlib import Path


def is_withheld(text: str) -> bool:
    """Recognize standalone disclosure exemptions in place of a name."""
    compact = re.sub(r"[^a-z0-9]", "", text.casefold()).removesuffix("asamended")
    return compact in {
        "5usc7342f4", "50usc4031i", "thenationalsecurityactof194750usc4031i",
    }


def anonymous_employee(record: dict) -> bool:
    return (record.get("name_and_title") or "").strip().casefold() == "an agency employee"


def anonymize(path: str = "data/interim/enriched.json") -> int:
    file_path = Path(path)
    data = json.loads(file_path.read_text())

    changed = 0
    for item in data:
        if anonymous_employee(item):
            item["donor_name"] = ""
            item["donor_title"] = ""
            item["donor_country"] = ""
            changed += 1

    if changed:
        file_path.write_text(json.dumps(data, indent=2))

    return changed
