import json

import pytest
import sqlite_utils

from foreign_gifts.pipeline.database import build_database
from foreign_gifts.pipeline.site_data import build_site_data, presidents_data


def record(description, value="500", **changes):
    return {
        "source_document": "A",
        "source_page": 1,
        "source_url": "https://example.org/notice.pdf",
        "name_and_title": "The Honorable John Kerry, Secretary of State",
        "recipient_name": "John Kerry",
        "recipient_title": "Secretary of State",
        "foreign_donor": "Nasser Judeh, Foreign Minister of Jordan",
        "donor_name": "Nasser Judeh",
        "donor_title": "Foreign Minister",
        "donor_country": "Jordan",
        "gift_description": description,
        "received": "2014-07-10",
        "estimated_value": value,
        "disposition": "Transferred to GSA",
        "circumstances": "Non-acceptance would cause embarrassment",
        **changes,
    }


@pytest.fixture
def built(tmp_path):
    records = [
        record("Wool rug."),
        record("Wool rug", source_document="B", disposition="Pending transfer to GSA"),
        record("Gold-plated rifle.", "2000", received="2016-02-01", disposition=[""]),
        record("Silver bowl.", name_and_title="An Agency Employee", recipient_name="", foreign_donor="Hidden Person"),
    ]
    (tmp_path / "in.json").write_text(json.dumps(records))

    def build(source):
        return build_database(
            str(tmp_path / source), str(tmp_path / "gifts.db"), str(tmp_path / "gifts.csv"),
            str(tmp_path / "gifts.json"), str(tmp_path / "none.json"),
        )

    db = build("in.json")
    out = build_site_data(db, str(tmp_path / "site"))
    files = {name: json.loads((tmp_path / "site" / f"{name}.json").read_text()) for name in ("gifts", "summary", "unusual")}
    return NSpace(tmp_path, build, db, files)


class NSpace:
    def __init__(self, path, build, db, files):
        self.path, self.build, self.db, self.files = path, build, db, files


def test_duplicates_are_kept_in_the_database_but_counted_once_on_the_site(built):
    assert sqlite_utils.Database(built.db)["gifts"].count == 4
    summary = built.files["summary"]
    assert (summary["gifts"], summary["duplicates"], summary["totalValue"]) == (3, 1, 3000)
    assert (summary["firstYear"], summary["lastYear"]) == (2014, 2016)


def test_site_preserves_pdf_citations(built):
    table = built.files["gifts"]
    for row in table["rows"]:
        assert row[table["fields"].index("sources")] == [["A", "https://example.org/notice.pdf", 1]]


def test_anonymous_employee_donor_is_not_published(built):
    assert "Hidden Person" not in json.dumps(built.files["gifts"])


def test_firearm_is_listed_as_unusual(built):
    table = built.files["gifts"]
    names = {row[table["fields"].index("id")]: row[table["fields"].index("gift")] for row in table["rows"]}
    tags = {names[u["id"]]: [tag for tag, _ in u["reasons"]] for u in built.files["unusual"]}
    assert "Firearm" in tags["Gold-plated rifle."]
    assert "Wool rug." not in tags


def test_rebuilding_from_the_exported_json_changes_nothing(built):
    before = (built.path / "gifts.json").read_text()
    built.build("gifts.json")
    assert (built.path / "gifts.json").read_text() == before


def test_exported_blank_disposition_and_null_title_round_trip():
    from foreign_gifts.pipeline.database import _build_row

    raw = record("Silver bowl.", disposition=[""], donor_name="Republic of Iraq", donor_title="Government of Iraq")
    exported = _build_row(raw, 42)
    assert exported["donor_title"] is None and exported["disposition"] == ""
    assert _build_row(exported, 1) == exported


def test_presidents_are_separated_by_term():
    def row(received, term_year):
        return {
            "first_family": "core" if received else "",
            "recipient_name_std": "Donald J. Trump",
            "received": received,
            "term_year": term_year,
        }

    data = presidents_data([row("2017-05-01", 1), row("2025-05-01", 1), row("", None)])
    assert [(p["name"], p["start"], p["fullYears"]) for p in data["presidents"]] == [
        ("Donald J. Trump", "2017-01-20", [1, 2, 3]),
        ("Donald J. Trump", "2025-01-20", []),
    ]
    assert data["undated"] == 1
