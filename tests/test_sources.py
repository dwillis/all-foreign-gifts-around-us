import csv
import json
import sqlite3

import click
import pytest

from foreign_gifts.pipeline.anonymize import anonymize
from foreign_gifts.pipeline.combine import combine
from foreign_gifts.pipeline.database import build_database
from foreign_gifts.pipeline.enrich import enrich
from tests.test_combine import RECORD


def test_merged_sources_survive_enrichment_and_database_upgrade(tmp_path):
    raw = tmp_path / "extracted"
    raw.mkdir()
    first = {"source_document": "A", "source_url": "https://example.org/a.pdf", "source_page": 3}
    second = {"source_document": "B", "source_url": "https://example.org/b.pdf", "source_page": 9}
    (raw / "a.json").write_text(json.dumps([{**RECORD, **first, "disposition": "Pending"}]))
    (raw / "b.json").write_text(json.dumps([{**RECORD, **second, "disposition": "Transferred to NARA"}]))

    combined = combine(str(raw), str(tmp_path / "combined.json"))
    enriched = tmp_path / "enriched.json"
    # Adding source fields should not cause new calls for previously enriched gifts.
    enriched.write_text(json.dumps([{**RECORD, "recipient_name": "Jane Doe", "donor_name": "John Smith"}]))
    enrich(combined, str(enriched), model_id="unused")
    anonymize(str(enriched))
    db, table, snapshot = (tmp_path / f"gifts.{ext}" for ext in ("db", "csv", "json"))
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE gifts (id INTEGER PRIMARY KEY, gift_description TEXT)")
        conn.execute("INSERT INTO gifts VALUES (1, 'old')")
    build_database(str(enriched), str(db), str(table), str(snapshot))
    [row] = json.loads(snapshot.read_text())
    assert {key: row[key] for key in first} == first
    assert row["additional_sources"] == [second]
    assert row["recipient_name"] == "Jane Doe"
    assert row["disposition"] == "Transferred to NARA"
    with table.open() as f:
        [csv_row] = csv.DictReader(f)
    assert csv_row["source_page"] == "3"
    assert json.loads(csv_row["additional_sources"]) == [second]
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        [db_row] = conn.execute("SELECT * FROM gifts")
        assert {key: db_row[key] for key in first} == first
        assert json.loads(db_row["additional_sources"]) == [second]
        assert conn.execute("SELECT count(*) FROM gifts_fts WHERE gifts_fts MATCH 'Vase'").fetchone()[0] == 1


@pytest.mark.parametrize("records", [[], [RECORD]])
def test_incomplete_rebuild_preserves_published_files(tmp_path, records):
    path = tmp_path / "enriched.json"
    path.write_text(json.dumps(records))
    outputs = [tmp_path / f"gifts.{ext}" for ext in ("db", "csv", "json")]
    for output in outputs:
        output.write_text("previous")
    with pytest.raises(click.ClickException):
        build_database(str(path), *map(str, outputs))
    assert all(output.read_text() == "previous" for output in outputs)


def test_published_sources_agree_across_formats():
    from pathlib import Path

    data = Path(__file__).resolve().parents[1] / "data"
    records = json.loads((data / "gifts.json").read_text())
    assert records
    with sqlite3.connect(f"file:{data / 'gifts.db'}?mode=ro", uri=True) as db, (data / "gifts.csv").open() as f:
        db.row_factory = sqlite3.Row
        for row, sql, text in zip(records, db.execute("SELECT * FROM gifts ORDER BY id"), csv.DictReader(f), strict=True):
            assert row["id"] == sql["id"] == int(text["id"])
            for field in ("source_document", "source_url"):
                assert row[field] == sql[field] == text[field]
            assert row["source_page"] == sql["source_page"] == int(text["source_page"])
            assert row["additional_sources"] == json.loads(sql["additional_sources"]) == json.loads(text["additional_sources"])
            for source in [row, *row["additional_sources"]]:
                assert source["source_document"]
                assert source["source_url"].startswith("https://")
                assert isinstance(source["source_page"], int) and source["source_page"] >= 1


def test_snapshot_includes_early_annual_reports_and_correction():
    from pathlib import Path

    data = Path(__file__).resolve().parents[1] / "data"
    rows = json.loads((data / "gifts.json").read_text())
    for doc, year in (("06-6688", "2005"), ("E7-23674", "2006"), ("E8-29759", "2007")):
        assert any(r["source_document"] == doc and r["received"].startswith(year) for r in rows)

    [gift] = [
        row for row in rows
        if row["source_document"] == "E8-29759" and row["estimated_value"] == 147000
        and "Condoleezza Rice" in row["name_and_title"]
    ]
    assert gift["donor_country"] == "Saudi Arabia"
    assert any(s["source_document"] == "E9-969" for s in gift["additional_sources"])
