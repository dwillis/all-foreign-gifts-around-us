"""Apply reviewed Federal Register amendments to the original notice's rows."""

import json
import re
import unicodedata
from pathlib import Path

import click

from foreign_gifts.models import GiftRecord

CORRECTIONS = json.loads(Path(__file__).with_suffix(".json").read_text())


def _anchor(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if c.isalnum())


def check_notices(metadata_path: str, filenames: set[str]) -> None:
    """Stop before an unreviewed correction can be counted as extra gifts."""
    path = Path(metadata_path)
    if not path.exists():
        return
    for item in json.loads(path.read_text())["results"]:
        doc = item.get("document_number")
        if doc not in filenames or doc in CORRECTIONS:
            continue
        title = item.get("title") or ""
        if (item.get("type") or "").casefold() != "correction" and not re.search(r"\bcorrections?\b", title, re.I):
            continue
        year = re.search(r"calendar year (\d{4})", title, re.I)
        if year and int(year[1]) < 2005:
            continue
        raise click.ClickException(
            f"Unreviewed correction {doc}. Review the notice and add its amendments to corrections.json."
        )


def apply_corrections(document: str, rows: list[dict]) -> list[dict]:
    """Use PDF page and a unique description fragment, never generated row IDs."""
    for doc, notice in CORRECTIONS.items():
        if document != notice["target"]:
            continue
        replacements = {}
        for rule in notice["amendments"]:
            phrase = rule["description_contains"]
            matches = [
                i for i, row in enumerate(rows)
                if row.get("source_page") == rule["original_page"]
                and _anchor(phrase) in _anchor(row["gift_description"])
            ]
            if len(matches) != 1 or matches[0] in replacements:
                raise click.ClickException(
                    f"Correction {doc}: expected one unambiguous target for {phrase!r} "
                    f"in {document} page {rule['original_page']}, found {len(matches)}. Review the extraction."
                )

            index = matches[0]
            original = rows[index]
            refs = list(original.get("additional_sources", []))
            ref = {"source_document": doc, "source_url": notice["pdf_url"], "source_page": rule["correction_page"]}
            if ref not in refs:
                refs.append(ref)
            # One published bundle can be corrected into several distinct gifts.
            replacements[index] = []
            for fields in rule["replace"]:
                if not fields or fields.keys() - GiftRecord.model_fields.keys():
                    raise ValueError(f"Invalid correction fields for {doc}: {fields}")
                updated = {**original, **fields, "additional_sources": refs}
                GiftRecord.model_validate(updated)
                replacements[index].append(updated)
            if not replacements[index]:
                raise ValueError(f"Correction {doc} has no replacement for {phrase!r}")
        rows = [result for i, row in enumerate(rows) for result in replacements.get(i, [row])]
    return rows
