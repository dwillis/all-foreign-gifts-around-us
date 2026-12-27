"""Synchronize the static landing page and Datasette metadata with a release."""

import json
import re
from collections import Counter
from pathlib import Path

import click


def render_site(rows: list[dict], directory: Path) -> dict[Path, str]:
    """Prepare the generated fields before any release files are replaced."""
    index = directory / "index.html"
    metadata = directory / "metadata.json"
    if not index.exists() and not metadata.exists():
        return {}
    years = sorted({row["received"][:4] for row in rows if (row["received"] or "")[:4].isdigit()})
    span = "Unknown" if not years else "–".join(dict.fromkeys((years[0], years[-1])))
    counts = Counter(row["gift_kind"] for row in rows)
    stats = {
        "total": f"{len(rows):,}",
        "years": span,
        "countries": f"{len({row['donor_country'] for row in rows if row['donor_country']}):,}",
        "tangible": f"{counts['tangible']:,}",
        "travel": f"{counts['travel']:,}",
    }
    html = index.read_text()
    for key, value in stats.items():
        pattern = f'(?<=data-stat="{key}">)[^<]*'
        html, matches = re.subn(pattern, value, html)
        if matches != 1:
            raise click.ClickException(f"Expected one data-stat marker for {key} in {index}")
    config = json.loads(metadata.read_text())
    config["description"] = (
        f"{stats['total']} reported gifts to U.S. federal employees from foreign governments "
        f"({span}), including {stats['tangible']} tangible gifts and {stats['travel']} gifts of travel. "
        f"Federal Register records with {stats['countries']} distinct donor country labels."
    )
    return {index: html, metadata: json.dumps(config, indent=2, ensure_ascii=False) + "\n"}
