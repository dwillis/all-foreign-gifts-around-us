import json
from unittest.mock import Mock

import pytest
import requests

from foreign_gifts.pipeline import fetch, pdfs


def test_fetch_downloads_all_pages_with_filters_and_skips_missing_pdf(tmp_path, monkeypatch):
    notices = [
        {"document_number": "A", "pdf_url": "https://example.org/a.pdf"},
        {"document_number": "B", "pdf_url": None},
        {"document_number": "C", "pdf_url": "https://example.org/c.pdf"},
    ]
    get = Mock(side_effect=[
        Mock(json=lambda: {"count": 3, "total_pages": 2, "next_page_url": "page2", "results": notices[:2]}),
        Mock(json=lambda: {"count": 3, "total_pages": 2, "results": notices[2:]}),
        Mock(content=b"first"),
        Mock(content=b"last"),
    ])
    monkeypatch.setattr(requests, "get", get)
    manifest = fetch.save_documents(str(tmp_path / "manifest.json"))
    saved = json.loads((tmp_path / "manifest.json").read_text())
    assert saved["results"] == notices
    assert not saved.get("next_page_url")
    assert [c.kwargs["params"]["page"] for c in get.call_args_list] == [1, 2]
    for call in get.call_args_list:
        assert call.kwargs["params"]["conditions[term]"] == fetch.SEARCH_TERM
        assert call.kwargs["params"]["conditions[agencies][]"] == fetch.AGENCIES

    pdfs.download_pdfs(manifest, str(tmp_path))
    assert (tmp_path / "a.pdf").read_bytes() == b"first"
    assert (tmp_path / "c.pdf").read_bytes() == b"last"
    assert pdfs.download_pdfs(manifest, str(tmp_path)) == []


def test_incomplete_pagination_does_not_replace_previous_manifest(tmp_path, monkeypatch):
    out = tmp_path / "manifest.json"
    out.write_text("prior snapshot")
    page = {"count": 2, "total_pages": 2, "results": [{"document_number": "A"}]}
    monkeypatch.setattr(fetch, "_fetch_page", Mock(return_value=page))
    with pytest.raises(ValueError, match="distinct documents"):
        fetch.save_documents(str(out))
    assert out.read_text() == "prior snapshot"
