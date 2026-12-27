import pytest

from foreign_gifts.pipeline.site_data import COMPARISON_FLOOR
from foreign_gifts.pipeline.standardize import DOLLAR_YEAR, REFERENCE_DIR, Standardizer, _read, load_cpi, standardize_rows


@pytest.fixture(scope="module")
def standardizer():
    return Standardizer()


def gift(**changes):
    return {
        "id": 1,
        "name_and_title": "The Honorable John Kerry, Secretary of State",
        "recipient_name": "John Kerry",
        "recipient_title": "Secretary of State",
        "foreign_donor": "Xi Jinping, President of the People's Republic of China",
        "donor_name": "Xi Jinping",
        "donor_country": "People's Republic of China",
        "gift_description": "Porcelain vase.",
        "received": "2014-07-10",
        "estimated_value": 500.0,
        "disposition": "Transferred to GSA",
        **changes,
    }


def test_country_aliases_merge(standardizer):
    short = standardizer.standardize(gift(donor_country="China"))
    long = standardizer.standardize(gift())
    assert short["donor_country_std"] == long["donor_country_std"] == "China"
    assert long["donor_iso3"] == "CHN"
    assert long["donor_type"] == "country"


def test_unknown_country_is_reported():
    standardizer = Standardizer()
    standardizer.standardize(gift(donor_country="Atlantis", foreign_donor="King of Atlantis"))
    assert standardizer.unmatched_countries == {"Atlantis": 1}


@pytest.mark.parametrize("name", ["Joseph R. Biden Jr.", "Joseph R. Biden, Jr."])
def test_recipient_spellings_merge(standardizer, name):
    assert standardizer.standardize(gift(recipient_name=name))["recipient_name_std"] == "Joseph R. Biden Jr."


@pytest.mark.parametrize(
    "changes",
    [{"foreign_donor": "5 U.S.C. 7342(f)(4)", "donor_country": "", "donor_name": ""}, {"name_and_title": "An Agency Employee"}],
)
def test_withheld_donors_stay_blank(standardizer, changes):
    result = standardizer.standardize(gift(**changes))
    assert result["donor_type"] == "withheld"
    assert not (result["donor_country_std"] or result["donor_name_std"])


def test_office_only_recipients_are_named_by_date(standardizer):
    row = gift(name_and_title="President", recipient_name="", received="2008-05-01")
    assert standardizer.standardize(row)["recipient_name_std"] == "George W. Bush"
    assert standardizer.standardize({**row, "received": "2010-05-01"})["recipient_name_std"] != "George W. Bush"


@pytest.mark.parametrize(
    "received, administration",
    [("2017-01-19", "Barack Obama"), ("2017-01-20", "Donald J. Trump"), ("2017", ""), ("2017-01", ""), ("2018", "Donald J. Trump"), ("", "")],
)
def test_administration(standardizer, received, administration):
    assert standardizer.standardize(gift(received=received))["administration"] == administration


def test_duplicates_need_a_full_match():
    rows = [
        gift(id=1, disposition="Pending transfer to GSA"),
        gift(id=2, gift_description="Porcelain vase"),
        gift(id=3, estimated_value=900.0),
        gift(id=4, recipient_name="", name_and_title="An Agency Employee"),
        gift(id=5, recipient_name="", name_and_title="An Agency Employee"),
    ]
    standardize_rows(rows)
    assert [r["duplicate_of"] for r in rows] == [None, 1, None, None, None]


@pytest.mark.parametrize(
    "received, term_year",
    [
        ("2009-01-20", 1), ("2010-01-19", 1), ("2010-01-20", 2), ("2017-01-19", 8), ("2017-01-20", 1),
        ("2020-01-19", 3), ("2020-01-20", 4), ("2025-02-01", 1), ("2022-07", 2), ("2022-01", None), ("2022", None), ("", None),
    ],
)
def test_term_year_runs_from_inauguration_day(standardizer, received, term_year):
    assert standardizer.standardize(gift(received=received))["term_year"] == term_year


@pytest.mark.parametrize(
    "name, received, expected",
    [
        ("Joseph R. Biden Jr.", "2022-05-01", "core"),
        ("Joseph R. Biden Jr.", "2012-05-01", ""),  # as vice president
        ("Barack Obama; Michelle Obama", "2012-05-01", "core"),
        ("Ivanka Trump", "2018-05-01", "staff"),
        ("Melania Trump; Ivanka Trump", "2018-05-01", "core"),
        ("First Family", "2018-05-01", "core"),
        ("Michael R. Pence", "2018-05-01", ""),
    ],
)
def test_first_family(standardizer, name, received, expected):
    assert standardizer.standardize(gift(recipient_name=name, received=received))["first_family"] == expected


def test_constant_dollars(standardizer):
    assert standardizer.standardize(gift(received="2024-05-01"))["value_2024"] == 500
    assert standardizer.standardize(gift(received="2014-05-01"))["value_2024"] == pytest.approx(662.53, abs=0.01)
    assert standardizer.standardize(gift(estimated_value=None))["value_2024"] is None


def test_comparison_floor_is_above_every_reporting_threshold():
    cpi = load_cpi()
    thresholds = [(int(t["start_year"]), int(t["minimal_value"])) for t in _read(REFERENCE_DIR, "thresholds")]
    for year in cpi:
        threshold = [value for start, value in thresholds if start <= year][-1]
        assert threshold * cpi[DOLLAR_YEAR] / cpi[year] <= COMPARISON_FLOOR


def test_identical_gifts_in_one_notice_are_not_hidden():
    rows = [gift(id=i, source_document=doc) for i, doc in enumerate(["A", "A", "B", "B"], 1)]
    standardize_rows(rows)
    assert [r["duplicate_of"] for r in rows] == [None, None, 1, 2]
