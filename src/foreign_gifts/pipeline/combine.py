"""Deduplicate per-document extraction JSON into a single combined file."""

import json
from pathlib import Path

import click

SOURCE_FIELDS = ("source_document", "source_url", "source_page")


def combine_json_files(directory: str) -> list[dict]:
    root = Path(directory)
    partial = next(root.glob("*.json.partial"), None)
    if partial:
        raise click.ClickException(f"Incomplete extraction {partial}. Run extract again before combining.")

    seen: dict[tuple, dict] = {}
    for file_path in sorted(root.glob("*.json")):
        for item in json.loads(file_path.read_text()):
            dispositions = item.pop("disposition", [])
            if not isinstance(dispositions, list):
                dispositions = [dispositions]
            source = {key: item.pop(key, None) for key in SOURCE_FIELDS}
            # A table can continue a donor or recipient from a previous page.
            references = item.pop("additional_sources", [])
            item_key = tuple(sorted(item.items()))
            if item_key not in seen:
                seen[item_key] = {**item, "disposition": [], **source, "additional_sources": []}

            existing = seen[item_key]
            existing["disposition"].extend(dispositions)
            for reference in [source, *references]:
                if not reference["source_document"] or all(existing[k] == reference[k] for k in SOURCE_FIELDS):
                    continue
                if reference not in existing["additional_sources"]:
                    existing["additional_sources"].append(reference)

    return list(seen.values())


def combine(
    input_dir: str = "data/interim/extracted",
    output_path: str = "data/interim/combined.json",
) -> str:
    combined = combine_json_files(input_dir)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(combined, indent=2))
    return str(out)
