import json
from pathlib import Path

import click
import pytest

from foreign_gifts.pipeline.combine import REVIEWED_MERGES, combine_json_files
from foreign_gifts.pipeline.corrections import CORRECTIONS


@pytest.fixture(autouse=True)
def isolate_review_pairs(monkeypatch):
    # The two-row fixtures omit the unrelated corrected crown on page 28 of 2011-794.
    monkeypatch.delitem(CORRECTIONS, "2011-6457")


def _pair(rule):
    shared = {"received": rule["received"], "estimated_value": rule["estimated_value"]}
    return (
        {**shared, **rule["primary"], "disposition": "Transferred to GSA"},
        {**shared, **rule["repeat"], "disposition": "Pending"},
    )


@pytest.mark.parametrize("rule", REVIEWED_MERGES, ids=lambda r: r["primary"]["gift_description"][:26])
def test_review_preserves_both_citations_and_dispositions(tmp_path, rule):
    primary, repeat = _pair(rule)
    (tmp_path / "first.json").write_text(json.dumps([repeat]))
    (tmp_path / "second.json").write_text(json.dumps([primary]))
    [merged] = combine_json_files(tmp_path)
    assert merged["source_document"] == primary["source_document"]
    assert merged["source_page"] == primary["source_page"]
    assert merged["additional_sources"] == [{
        "source_document": repeat["source_document"], "source_page": repeat["source_page"], "source_url": None,
    }]
    assert merged["disposition"] == ["Transferred to GSA", "Pending"]
    assert merged["gift_description"] == rule.get("corrected_description", primary["gift_description"])


@pytest.mark.parametrize("change", [
    {"source_page": 9}, {"foreign_donor": "Different"}, {"received": "2018-06-01"},
    {"estimated_value": "3600.00"}, {"gift_description": "A single Rado watch"},
])
def test_anonymous_exception_is_limited_to_the_reviewed_bundle(tmp_path, change, capsys):
    rule = next(r for r in REVIEWED_MERGES if "Rado" in r["primary"]["gift_description"])
    primary, repeat = _pair(rule)
    (tmp_path / "a.json").write_text(json.dumps([primary, {**repeat, **change}]))
    assert len(combine_json_files(tmp_path)) == 2
    assert "Skipped reviewed merge" in capsys.readouterr().err


def test_review_cannot_fold_two_rows_from_one_notice_into_one(tmp_path):
    primary, repeat = _pair(REVIEWED_MERGES[0])
    path = tmp_path / "a.json"
    path.write_text(json.dumps([primary, repeat, repeat]))
    with pytest.raises(click.ClickException, match="Ambiguous reviewed merge"):
        combine_json_files(tmp_path)
    path.write_text(json.dumps([primary, repeat, {**primary, "source_document": repeat["source_document"]}]))
    with pytest.raises(click.ClickException, match="Overlapping sources"):
        combine_json_files(tmp_path)


def test_published_review_decisions():
    rows = json.loads((Path(__file__).resolve().parents[1] / "data/gifts.json").read_text())
    for rule in REVIEWED_MERGES:
        primary, repeat = _pair(rule)
        candidates = [r for r in rows if r["received"] == rule["received"]
                      and r["estimated_value"] == float(rule["estimated_value"])
                      and r["gift_description"] in {primary["gift_description"], repeat["gift_description"],
                                                    rule.get("corrected_description")}
                      and r["source_document"] in {primary["source_document"], repeat["source_document"]}]
        [gift] = candidates
        assert gift["source_document"] == primary["source_document"]
        assert any(s["source_document"] == repeat["source_document"] and s["source_page"] == repeat["source_page"]
                   for s in gift["additional_sources"])
    [watch] = [r for r in rows if r["gift_description"] == "Baron Philippe Men's Watch"
               and r["received"] == "2017-01-17"]
    assert watch["donor_country"] == "Qatar" and "Philippe" not in watch["foreign_donor"]
    assert len([r for r in rows if r["received"] == "2018-05-26" and r["estimated_value"] == 8000
                and "Rolex" in r["gift_description"]]) == 4
    assert len([r for r in rows if r["received"] == "2017-07-04" and r["estimated_value"] == 500
                and "ceremonial pistol" in r["gift_description"].lower()]) == 3
