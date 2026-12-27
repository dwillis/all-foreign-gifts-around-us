import json
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from foreign_gifts.cli import cli
from foreign_gifts.pipeline.database import _build_row, build_database
from foreign_gifts.pipeline.quality import compare, summarize
from tests.test_combine import RECORD


GIFT = {**RECORD, "source_document": "A", "source_page": 1, "recipient_name": "Jane Doe",
        "donor_country": "Testland"}


def test_quality_flags_invalid_dates_and_excludes_redactions():
    rows = [
        {**GIFT, "received": "2020-02-30", "donor_country": ""},
        {**GIFT, "received": "2020-02", "recipient_name": ""},
        {**GIFT, "received": "2020", "name_and_title": "An Agency Employee"},
        {**GIFT, "received": "", "recipient_name": "", "name_and_title": "5 USC 7342 (f)(4)",
         "foreign_donor": "5 U.S.C. § 7342(f)(4), as amended"},
    ]
    records = [_build_row(row, i) for i, row in enumerate(rows, 1)]
    assert records[1]["donor_country"] == "Testland"  # A donor can be identified only by country.
    assert not records[2]["donor_country"] and not records[3]["donor_country"]
    report = compare([], records)
    assert report["current"]["missing_dates"] == 1
    assert report["issue_ids"] == {
        "invalid_dates": [1], "missing_donor_details": [1], "missing_recipient_details": [2],
    }


def test_check_only_and_partial_notice_loss(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "input.json"
    source.write_text(json.dumps([GIFT, {**GIFT, "source_page": 2}]))
    outputs = [Path("data") / f"gifts.{suffix}" for suffix in ("db", "csv", "json")]
    runner = CliRunner()
    command = ["pipeline", "build-db", "--input", str(source)]
    result = runner.invoke(cli, [*command, "--check-only"])
    assert result.exit_code == 0, result.output
    assert not any(p.exists() for p in outputs)
    assert runner.invoke(cli, command).exit_code == 0
    before = [p.read_bytes() for p in outputs]
    other = {**GIFT, "source_document": "B", "received": "2021-02-04"}
    source.write_text(json.dumps([GIFT, other, other]))
    for flags in ([], ["--check-only"]):
        result = runner.invoke(cli, command + flags)
        assert result.exit_code == 1 and "Fewer records citing A" in result.output
        assert [p.read_bytes() for p in outputs] == before
    report = json.loads((tmp_path / "input.quality.json").read_text())
    assert report["removed_years"] == report["removed_documents"] == []
    assert report["changes"] == {"by_year": {"2020": -1, "2021": 2}, "by_document": {"A": -1, "B": 2},
                                 "records": 1, "value_usd": 500}
    assert runner.invoke(cli, command + ["--allow-coverage-loss"]).exit_code == 0
    assert len(json.loads(outputs[-1].read_text())) == 3


@pytest.mark.parametrize("bad", [
    {"estimated_value": "NaN"}, {"estimated_value": "Infinity"}, {"source_page": -1},
    {"additional_sources": [{"source_document": "B", "source_page": 0}]},
])
def test_invalid_fields_stop_even_with_override(tmp_path, bad):
    path = tmp_path / "input.json"
    path.write_text(json.dumps([{**GIFT, **bad}]))
    outputs = [tmp_path / f"gifts.{suffix}" for suffix in ("db", "csv", "json")]
    with pytest.raises(click.ClickException):
        build_database(str(path), *map(str, outputs), allow_coverage_loss=True)
    assert not any(output.exists() for output in outputs)


def test_published_snapshot_retains_historical_coverage():
    rows = json.loads((Path(__file__).resolve().parents[1] / "data/gifts.json").read_text())
    baseline = json.loads((Path(__file__).parent / "fixtures/notice_coverage.json").read_text())
    summary = summarize(rows)
    assert set(map(str, range(2005, 2025))) <= summary["by_year"].keys()
    for notice, count in baseline.items():
        assert summary["by_document"].get(notice, 0) >= count, notice
    assert summary["invalid_dates"] == 0
    assert any(r["foreign_donor"] == "United Arab Emirates" and not r["donor_name"]
               and r["donor_country"] == "United Arab Emirates" for r in rows)
    for name in ("Embassy of the United States in the Kingdom of the Netherlands",
                 "Agricultural Research Service (ARS)"):
        assert any(r["name_and_title"] == name and r["recipient_name"] == name for r in rows)
    assert all(not (r["donor_country"] or r["donor_name"] or r["donor_title"])
               for r in rows if r["name_and_title"] == "An Agency Employee")
