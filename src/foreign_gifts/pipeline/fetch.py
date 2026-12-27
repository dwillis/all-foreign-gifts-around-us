"""Fetch Federal Register document metadata for foreign-gifts notices."""

import json
from pathlib import Path

import requests

BASE_URL = "https://www.federalregister.gov/api/v1/documents"
SEARCH_TERM = '"Gifts to Federal Employees from Foreign Government Sources"'
AGENCIES = ["state-department"]


def _fetch_page(term: str, agencies, page: int) -> dict:
    params = {"conditions[term]": term, "format": "json", "page": page}
    if agencies:
        params["conditions[agencies][]"] = agencies

    response = requests.get(BASE_URL, params=params, timeout=60)
    response.raise_for_status()
    return response.json()


def fetch_documents(term: str = SEARCH_TERM, agencies=AGENCIES, page: int | None = None) -> dict:
    """Fetch all pages by default, or a single page when explicitly requested."""
    if page is not None:
        return _fetch_page(term, agencies, page)

    first = _fetch_page(term, agencies, 1)
    documents = {}
    current = first
    number = 1
    while True:
        for item in current["results"]:
            documents[item["document_number"]] = item
        if "total_pages" in first:
            if number >= first["total_pages"]:
                break
        elif not current.get("next_page_url"):
            break
        number += 1
        current = _fetch_page(term, agencies, number)

    # A changing result set can shift notices between pages. Don't overwrite
    # the previous manifest with an incomplete snapshot.
    if len(documents) != first.get("count", len(documents)):
        raise ValueError(f"Expected {first['count']} notices, received {len(documents)} distinct documents")
    return {**first, "next_page_url": None, "results": list(documents.values())}


def save_documents(output_path: str = "data/raw/federal_register.json") -> str:
    data = fetch_documents()
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(out)
    return str(out)
