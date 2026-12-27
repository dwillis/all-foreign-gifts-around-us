import json

import click
import pytest

from foreign_gifts.pipeline.combine import combine, combine_json_files
from foreign_gifts.pipeline.corrections import CORRECTIONS
from foreign_gifts.pipeline.extract import extract_directory_or_file
from tests.test_combine import RECORD


ORIGINAL = {**RECORD, "source_document": "A", "source_page": 3, "disposition": "Pending"}
CITATION = {"source_document": "B", "source_page": 5, "source_url": "https://example.org/b.pdf"}


@pytest.fixture
def amendment(monkeypatch):
    monkeypatch.setitem(CORRECTIONS, "B", {
        "target": "A",
        "pdf_url": CITATION["source_url"],
        "amendments": [{
            "original_page": 3,
            "description_contains": "VASE",
            "correction_page": 5,
            "replace": [
                {"gift_description": "Vase", "estimated_value": "400", "disposition": "Transferred"},
                {"gift_description": "Stand", "estimated_value": "50"},
            ],
        }],
    })


def test_split_replaces_original_and_ignores_stale_correction_cache(tmp_path, amendment):
    (tmp_path / "A.json").write_text(json.dumps([{**ORIGINAL, "additional_sources": [CITATION]}]))
    (tmp_path / "B.json").write_text(json.dumps([{**RECORD, **CITATION, "estimated_value": "999"}]))
    (tmp_path / "B.json.partial").write_text("interrupted")
    vase, stand = combine_json_files(tmp_path)
    assert (vase["estimated_value"], vase["disposition"]) == ("400", ["Transferred"])
    assert (stand["gift_description"], stand["estimated_value"]) == ("Stand", "50")
    for row in (vase, stand):
        assert row["source_document"] == "A" and row["source_page"] == 3
        assert row["additional_sources"] == [CITATION]


@pytest.mark.parametrize("rows", [[], [ORIGINAL, ORIGINAL], [{**ORIGINAL, "source_page": 2}]])
def test_missing_or_ambiguous_target_does_not_overwrite_output(tmp_path, amendment, rows):
    source = tmp_path / "source"
    source.mkdir()
    (source / "A.json").write_text(json.dumps(rows))
    out = tmp_path / "combined.json"
    out.write_text("previous")
    with pytest.raises(click.ClickException, match="unambiguous target"):
        combine(source, out)
    assert out.read_text() == "previous"


def test_orphan_correction_is_not_a_gift(tmp_path, amendment):
    (tmp_path / "B.json").write_text(json.dumps([{**RECORD, **CITATION}]))
    with pytest.raises(click.ClickException, match="Missing original"):
        combine_json_files(tmp_path)


def test_reviewed_prose_correction_applies_without_model_or_cache(tmp_path):
    pdf = tmp_path / "2011-6457.pdf"
    pdf.touch()
    assert extract_directory_or_file(pdf, tmp_path, None) == 0
    original = {**ORIGINAL, "source_document": "2011-794", "source_page": 28,
                "gift_description": "Churima–Ching gold crown reproduction"}
    (tmp_path / "2011-794.json").write_text(json.dumps([original]))
    [gift] = combine_json_files(tmp_path)
    assert gift["foreign_donor"].endswith(", Republic of Korea")
    assert gift["additional_sources"][0]["source_document"] == "2011-6457"


@pytest.mark.parametrize("metadata", [{"title": "Gifts; Correction", "type": "Notice"}, {"type": "Correction"}])
def test_new_correction_requires_review_before_extraction_or_combine(tmp_path, metadata):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"results": [
        {**metadata, "document_number": "NEW", "pdf_url": "https://example.org/new.pdf"}
    ]}))
    pdf = tmp_path / "new.pdf"
    pdf.touch()
    with pytest.raises(click.ClickException, match="Unreviewed correction NEW"):
        extract_directory_or_file(pdf, tmp_path, None, metadata_path=manifest)
    raw = tmp_path / "extracted"
    raw.mkdir()
    (raw / "new.json").write_text(json.dumps([{**ORIGINAL, "source_document": "NEW"}]))
    with pytest.raises(click.ClickException, match="Unreviewed correction NEW"):
        combine_json_files(raw, manifest)
