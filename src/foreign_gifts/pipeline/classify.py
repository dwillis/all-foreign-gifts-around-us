"""Classify gift descriptions by type via LLM, and score how unusual each one is.

Results are saved in data/classifications.json, keyed by description text, and
`build-db` joins them on. The file is committed so the database can be rebuilt
without paying for the calls again, and only new descriptions are ever sent.
Descriptions with no saved result fall back to the rules in gift_types.py.
"""

import json
import os
from pathlib import Path

import click

from foreign_gifts.llm_client import get_model
from foreign_gifts.models import GiftClassification
from foreign_gifts.pipeline import enrich
from foreign_gifts.pipeline.gift_types import OTHER, classify_by_rules
from foreign_gifts.pipeline.standardize import is_travel

DEFAULT_PATH = "data/classifications.json"

SYSTEM_PROMPT = (
    "You classify gifts that foreign governments gave to U.S. officials, from their printed descriptions. "
    "gift_type: the category of the main or most valuable object. "
    "other_types: categories of any other objects in the same gift, excluding gift_type; otherwise empty. "
    "Classify the object, not its box, case or frame, and not what it depicts: a painting of a horse is art. "
    "items: a short plain name for each separate object, e.g. 'silk rug'. "
    "materials: notable materials, lowercase, e.g. 'gold', 'lapis lazuli'. "
    "unusual_score: 1 = standard diplomatic gift (watch, rug, pen, bowl, scarf, painting), "
    "3 = distinctive, 5 = genuinely surprising to a general reader. Judge the object, not its price; most gifts are 1 or 2. "
    "unusual_reason: for a score of 3 or more, one short factual phrase saying what is odd about it, "
    "using only the description; otherwise an empty string."
)


def classify_description(description: str, model) -> dict:
    response = model.prompt(description, system=SYSTEM_PROMPT, schema=GiftClassification)
    return GiftClassification.model_validate_json(response.text()).model_dump()


KINDS = {"gift": ("gift_description", list(GiftClassification.model_fields), classify_description)}
BATCH_SPECS = {"gift": (SYSTEM_PROMPT, GiftClassification)}


def load_classifications(path: str = DEFAULT_PATH) -> dict[str, dict]:
    file = Path(path)
    return json.loads(file.read_text()) if file.exists() else {}


def classify(
    input_path: str = "data/gifts.json",
    output_path: str = DEFAULT_PATH,
    model_id: str | None = None,
    workers: int = enrich.DEFAULT_WORKERS,
    batch: bool = False,
    limit: int | None = None,
) -> str:
    descriptions = dict.fromkeys(r.get("gift_description") for r in json.loads(Path(input_path).read_text()))
    done = load_classifications(output_path)
    checkpoint = Path(f"{output_path}.partial.jsonl")
    batch_state = Path(f"{output_path}.batch.json")
    results = enrich._load_checkpoint(checkpoint)

    # Travel is recognized by rule, so those descriptions never need a call.
    pending = [
        ("gift", d) for d in descriptions if d and d not in done and ("gift", d) not in results and not is_travel(d)
    ][:limit]
    if pending:
        model = get_model(model_id)
        if batch:
            enrich._run_batch(pending, results, checkpoint, batch_state, model, BATCH_SPECS, "Classify")
        elif batch_state.exists():
            raise click.ClickException(
                f"A batch is still outstanding. Collect it with --batch, or delete {batch_state} to ignore it."
            )
        else:
            enrich._run_calls(pending, results, checkpoint, model, workers, KINDS, "Classify")

    done.update({text: details for (_, text), details in results.items()})
    tmp = Path(f"{output_path}.tmp")
    tmp.write_text(json.dumps(done, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    os.replace(tmp, output_path)
    checkpoint.unlink(missing_ok=True)
    print(f"Classify: {len(pending)} call(s) made; {len(done)} description(s) classified in total")
    return output_path


CLASSIFICATION_COLUMNS = {
    "gift_type": str,
    "other_types": str,
    "items": str,
    "materials": str,
    "unusual_score": int,
    "unusual_reason": str,
    "classified_by": str,
}


def add_classifications(rows: list[dict], classifications: dict[str, dict]) -> None:
    """Add gift-type columns to every row in place. Lists are joined with '; '."""
    for row in rows:
        saved = classifications.get(row["gift_description"])
        details = saved or classify_by_rules(row["gift_description"])
        row.update(
            gift_type=details["gift_type"] or OTHER,
            other_types="; ".join(t for t in details["other_types"] if t != details["gift_type"]),
            items="; ".join(details["items"]),
            materials="; ".join(details["materials"]),
            unusual_score=details.get("unusual_score"),
            unusual_reason=details.get("unusual_reason") or "",
            classified_by="llm" if saved else "rules",
        )
