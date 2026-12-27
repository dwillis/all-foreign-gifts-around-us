"""Download Federal Register PDFs and look up their source metadata."""

import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

import requests

DEFAULT_METADATA = "data/raw/federal_register.json"


def pdf_sources(metadata_path: str) -> dict[str, dict]:
    """Index the API's document numbers and PDF URLs by downloaded filename."""
    metadata = json.loads(Path(metadata_path).read_text())
    sources = {}
    for item in metadata["results"]:
        url = item.get("pdf_url")
        if not url:
            print(f"Skipping {item['document_number']}: no PDF URL", file=sys.stderr)
            continue
        filename = Path(urlsplit(url).path).name
        sources[filename] = {
            "source_document": item.get("document_number") or Path(filename).stem,
            "source_url": url,
        }
    return sources


def download_pdfs(
    metadata_path: str = DEFAULT_METADATA,
    pdf_dir: str = "data/raw/pdfs",
) -> list[str]:
    pdf_dir_p = Path(pdf_dir)
    pdf_dir_p.mkdir(parents=True, exist_ok=True)

    downloaded = []
    for filename, source in pdf_sources(metadata_path).items():
        pdf_path = pdf_dir_p / filename
        if pdf_path.exists():
            continue

        response = requests.get(source["source_url"], timeout=60)
        response.raise_for_status()
        pdf_path.write_bytes(response.content)
        print(f"Downloaded {pdf_path}")
        downloaded.append(str(pdf_path))

    return downloaded
