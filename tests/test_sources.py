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
            assert set(row) == set(sql.keys()) == set(text)
            for field, value in row.items():
                if field == "additional_sources":
                    assert value == json.loads(sql[field]) == json.loads(text[field])
                else:
                    assert value == sql[field]
                    assert text[field] == ("" if value is None else str(value))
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


def test_rebuild_compares_coverage_and_preserves_ids_for_repeated_rows(tmp_path):
    path = tmp_path / "enriched.json"
    db, csv_path, snapshot = (tmp_path / f"gifts.{ext}" for ext in ("db", "csv", "json"))
    gift = {**RECORD, "source_document": "A", "source_page": 2}
    old = {**gift, "source_document": "C", "received": "2019"}
    path.write_text(json.dumps([old, gift, gift]))
    build_database(str(path), str(db), str(csv_path), str(snapshot))
    possible = {**gift, "source_document": "B", "foreign_donor": "Somebody else"}
    path.write_text(json.dumps([possible, gift, gift]))
    before = [f.read_bytes() for f in (db, csv_path, snapshot)]
    with pytest.raises(click.ClickException, match="Coverage decreased"):
        build_database(str(path), str(db), str(csv_path), str(snapshot))
    assert [f.read_bytes() for f in (db, csv_path, snapshot)] == before
    report = json.loads((tmp_path / "enriched.quality.json").read_text())
    assert report["removed_years"] == ["2019"] and report["removed_documents"] == ["C"]
    assert report["possible_duplicate_ids"] == [[2, 4], [3, 4]]
    assert report["current"]["value_usd"] == 1500
    assert report["previous"]["by_year"] == {"2019": 1, "2020": 2}
    build_database(str(path), str(db), str(csv_path), str(snapshot), allow_coverage_loss=True)
    assert [r["id"] for r in json.loads(snapshot.read_text())] == [2, 3, 4]


def test_published_gifts_apply_prose_and_table_corrections():
    from pathlib import Path

    rows = json.loads((Path(__file__).resolve().parents[1] / "data/gifts.json").read_text())
    assert not any(r["source_document"] in {"E9-969", "2011-6457", "2024-09344"} for r in rows)
    [crown] = [r for r in rows if "Churima-Ching" in r["gift_description"]]
    assert crown["donor_country"] == "Republic of Korea"
    assert crown["additional_sources"][0]["source_document"] == "2011-6457"
    original = [r for r in rows if r["source_document"] == "2024-03129"]
    corrected = [(r, s["source_page"]) for r in original for s in r["additional_sources"]
                 if s["source_document"] == "2024-09344"]
    assert len(corrected) == 50
    assert sum(r["estimated_value"] for r, _ in corrected) == 150565
    assert sorted(r["estimated_value"] for r, page in corrected if page == 6) == [
        555, 594, 605, 700, 780, 926, 1625, 3180,
    ]
    assert not any(r["estimated_value"] == 34860 for r in original)
    assert {r["estimated_value"] for r, _ in corrected if r["donor_country"] == "Saudi Arabia"} == {31655, 1950}
    [pin] = [r for r, _ in corrected if "18k Gold Pin" in r["gift_description"]]
    assert pin["recipient_name"] == "Joseph R. Biden Jr."
    assert sum("Royal Selangor" in r["gift_description"] for r in original) == 1


def test_published_repeated_rows_and_cross_notice_reprints():
    from pathlib import Path

    rows = json.loads((Path(__file__).resolve().parents[1] / "data/gifts.json").read_text())
    lodging = [r for r in rows if r["source_document"] == "2026-01805" and r["source_page"] == 10
               and r["estimated_value"] == 495 and "Lodging" in r["gift_description"]]
    assert len(lodging) == 2
    watches = [r for r in rows if "Rolex Oyster" in r["gift_description"] and r["estimated_value"] == 9000
               and r["source_document"] in {"2016-24481", "2018-00365"}]
    assert len(watches) == 2  # The other watch went to Zachary Sobeck.
    [watch] = [r for r in watches if "Polhemus" in r["name_and_title"]]
    assert watch["additional_sources"][0]["source_document"] == "2018-00365"
    [cufflinks] = [r for r in rows if "Burns" in r["name_and_title"]
                   and r["gift_description"] == "Cufflinks with Gold Stripes"]
    assert cufflinks["additional_sources"][0]["source_document"] == "2024-03129"
