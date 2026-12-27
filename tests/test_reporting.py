import csv
import json
import shutil
import sqlite3
from pathlib import Path
from unittest.mock import Mock

import pytest
from click.testing import CliRunner

from foreign_gifts.analysis.analyzer import GiftsAnalyzer
from foreign_gifts.analysis.enrichment import DataEnricher
from foreign_gifts.cli import cli
from foreign_gifts.normalization import gift_type, normalize_country
from foreign_gifts.pipeline import anonymize, classify, combine, database, enrich, extract, fetch, pdfs, site_data
from foreign_gifts.pipeline.site import render_site
from tests.test_combine import RECORD

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("description", [
    "TRAVEL: delegation visit", "Gift of Travel—Sponsored outing", "Gift of travel including meals",
    "Airfare and lodging", "Two nights hotel stay and 1 meal", "Lodging—One Night at Hotel",
    "Ground transportation in Georgia", "Reimbursement for Basic Travel Expenses",
    "Helicopter transport in Jordan", "Travel within Niger via U.N. World Food Programme plane",
])
def test_travel_with_and_without_label(description):
    assert gift_type(description) == "travel"


@pytest.mark.parametrize("description", [
    "Travel clock", "Travel bag: leather", "Handmade travel jewelry case", "Photographs of a trip",
    "Traveling Work Boat", "Framed embroidery of eagle descending in flight.",
])
def test_travel_accessories_are_tangible(description):
    assert gift_type(description) == "tangible"


@pytest.mark.parametrize(("raw", "expected"), [
    ("People’s Republic of China", "China"), ("  people's  republic of china ", "China"),
    ("U.A.E.", "United Arab Emirates"), ("Russian Federation", "Russia"), ("South Korea", "Republic of Korea"),
    ("Democratic People's Republic of Korea", "North Korea"), ("Korea", "Korea"),
    ("Democratic Republic of Congo", "Democratic Republic of the Congo"), ("Republic of Congo", "Republic of the Congo"),
    ("Unknown", None), ("Not specified", None), ("France; Germany", None), ("Testland", "Testland"),
])
def test_normalization_is_exact_and_idempotent(raw, expected):
    assert normalize_country(raw) == expected
    assert normalize_country(expected) == expected


def test_country_metadata_avoids_substring_matches():
    enricher = DataEnricher()
    assert enricher.get_country_info("People’s Republic of China")["code"] == "CN"
    assert enricher.get_country_info("North Korea")["code"] != "KR"
    assert enricher.get_country_info("Niger")["code"] != "NG"


@pytest.fixture
def release(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    shutil.copytree(ROOT / "site", "site")
    records = []
    for i, name in enumerate(("Jane Doe, Jr.", "Jane Doe Jr.", "Unknown", "", "  ", "An Agency Employee")):
        records.append({
            **RECORD, "recipient_name": name, "recipient_title": f"Title {i}",
            "source_document": "A", "source_page": i + 1, "received": "2010" if i else "2012-02",
            "gift_description": "Airfare and lodging" if i else "Travel clock",
            "donor_country": "People’s Republic of China" if i else "China",
        })
    source = Path("data/interim/enriched.json")
    source.parent.mkdir(parents=True)
    source.write_text(json.dumps(records))
    database.build_database()
    return GiftsAnalyzer()


def test_counts_rankings_and_search_agree(release):
    summary = release.get_summary_statistics()
    assert (summary["total_gifts"], summary["unique_countries"], summary["unique_recipients"]) == (6, 1, 1)
    [recipient] = release.get_top_recipients()
    assert recipient["name"] == "Jane Doe Jr." and recipient["gift_count"] == 2
    assert release.get_top_recipients(gift_type="travel")[0]["gift_count"] == 1
    assert release.get_summary_statistics("travel")["total_gifts"] == 5
    assert release.get_gifts_by_year()["2012"]["gift_count"] == 1
    assert len(release.search_gifts(country="People's Republic of China", year="2012")) == 1
    assert release.get_top_donor_countries(gift_type="travel")[0]["gift_count"] == 5
    [item] = release.search_gifts(gift_type="travel", recipient="Doe")
    assert (item["donor_country"], item["donor_country_raw"]) == ("China", "People’s Republic of China")
    assert release.get_gift_categories()["Travel & hospitality"] == 5


def test_site_rebuild_and_preview(release):
    page = Path("site/index.html")
    config = Path("site/metadata.json")
    assert 'data-stat="years">2010–2012<' in page.read_text()
    assert 'data-stat="countries">1<' in page.read_text()
    assert 'data-stat="travel">5<' in page.read_text()
    assert 'data-stat="tangible">1<' in page.read_text()
    assert "6 reported gifts" in json.loads(config.read_text())["description"]
    old = page.read_text(), config.read_text()
    source = Path("data/interim/enriched.json")
    rows = json.loads(source.read_text())
    source.write_text(json.dumps(rows + [{**rows[0], "received": "2025"}]))
    database.build_database(check_only=True)
    database.build_database(db_path="other.db", csv_path="other.csv", json_path="other.json")
    assert (page.read_text(), config.read_text()) == old
    database.build_database()
    assert 'data-stat="years">2010–2025<' in page.read_text()


@pytest.mark.parametrize("fmt", ["csv", "json", "jsonl"])
def test_filter_cli_and_export(release, fmt):
    runner = CliRunner()
    out = Path(f"selected.{fmt}")
    result = runner.invoke(cli, ["export", "--format", fmt, "--gift-type", "tangible", "--output", str(out)])
    assert result.exit_code == 0, result.exception
    if fmt == "csv":
        with out.open() as f:
            [row] = csv.DictReader(f)
    else:
        row = json.loads(out.read_text())
        if fmt == "json":
            [row] = row
        assert row["additional_sources"] == []
    assert row["gift_kind"] == "tangible" and row["gift_type"] == "Watches & clocks" and row["gift_description"] == "Travel clock"
    for cmd in ("stats", "search", "top-countries", "top-recipients", "valuable", "categories"):
        result = runner.invoke(cli, [cmd, "--gift-type", "travel"])
        assert result.exit_code == 0, result.exception
        assert "Travel clock" not in result.output


def test_site_matches_release_and_queries_execute():
    rows = json.loads((ROOT / "data/gifts.json").read_text())
    assert {r["gift_kind"] for r in rows} == {"travel", "tangible"}
    for path, content in render_site(rows, ROOT / "site").items():
        assert content == path.read_text()
    config = json.loads((ROOT / "site/metadata.json").read_text())["databases"]["gifts"]
    assert set(config["tables"]["gifts"]["columns"]) == set(rows[0])
    with sqlite3.connect(f"file:{ROOT / 'data/gifts.db'}?mode=ro", uri=True) as db:
        for query in config["queries"].values():
            assert db.execute(query["sql"]).fetchone()


def test_all_passes_batch_and_workers_only_to_enrichment(monkeypatch):
    for module, method in ((fetch, "save_documents"), (pdfs, "download_pdfs"), (extract, "extract_directory_or_file"),
                           (combine, "combine"), (enrich, "enrich"), (anonymize, "anonymize"),
                           (database, "build_database"), (classify, "classify"), (site_data, "build_site_data")):
        monkeypatch.setattr(module, method, Mock())
    runner = CliRunner()
    cmd = ["pipeline", "all", "--model", "claude-haiku-4.5", "--batch", "--workers"]
    assert runner.invoke(cli, [*cmd, "0"]).exit_code == 2
    fetch.save_documents.assert_not_called()
    result = runner.invoke(cli, [*cmd, "7"])
    assert result.exit_code == 0, result.exception
    enrich.enrich.assert_called_once_with(model_id="claude-haiku-4.5", workers=7, batch=True)
    extract.extract_directory_or_file.assert_called_once_with("data/raw/pdfs", "data/interim/extracted", "claude-haiku-4.5")


def test_incompatible_batch_stops_before_fetch(monkeypatch):
    from foreign_gifts import llm_client

    monkeypatch.setattr(llm_client, "get_model", lambda _: Mock(model_id="local"))
    monkeypatch.setattr(fetch, "save_documents", lambda: pytest.fail("should stop before fetch"))
    result = CliRunner().invoke(cli, ["pipeline", "all", "--model", "local", "--batch"])
    assert result.exit_code == 1 and "only works with Claude" in result.output
