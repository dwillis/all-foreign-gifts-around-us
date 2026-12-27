import json

from foreign_gifts.pipeline.combine import combine_json_files

RECORD = {
    "name_and_title": "The Honorable Jane Doe, Secretary of State",
    "gift_description": "Vase",
    "received": "2020-01-01",
    "estimated_value": "500.00",
    "foreign_donor": "His Excellency John Smith, Prime Minister of Testland",
    "circumstances": "Non-acceptance would cause embarrassment to donor and U.S. Government",
}

UNIQUE_RECORD = {**RECORD, "gift_description": "Sword"}


def _write(path, records):
    path.write_text(json.dumps(records))


def test_duplicate_records_merge_dispositions(tmp_path):
    _write(tmp_path / "a.json", [{**RECORD, "disposition": "Pending Transfer to NARA"}])
    _write(tmp_path / "b.json", [{**RECORD, "disposition": "Transferred to NARA"}])

    combined = combine_json_files(str(tmp_path))

    assert len(combined) == 1
    assert combined[0]["disposition"] == ["Pending Transfer to NARA", "Transferred to NARA"]


def test_distinct_records_are_not_merged(tmp_path):
    _write(tmp_path / "a.json", [{**RECORD, "disposition": "Transferred to NARA"}])
    _write(tmp_path / "b.json", [{**UNIQUE_RECORD, "disposition": "Transferred to NARA"}])

    combined = combine_json_files(str(tmp_path))

    assert len(combined) == 2
    descriptions = {item["gift_description"] for item in combined}
    assert descriptions == {"Vase", "Sword"}


def test_record_without_disposition_gets_empty_list(tmp_path):
    _write(tmp_path / "a.json", [dict(RECORD)])

    combined = combine_json_files(str(tmp_path))

    assert combined[0]["disposition"] == []


def test_preserve_references_from_continued_table_across_notices(tmp_path):
    first = {"source_document": "A", "source_url": "https://example.org/a.pdf", "source_page": 2}
    previous = {**first, "source_page": 1}
    second = {"source_document": "B", "source_url": "https://example.org/b.pdf", "source_page": 4}
    _write(tmp_path / "a.json", [{**RECORD, **first, "additional_sources": [previous]}])
    _write(tmp_path / "b.json", [{**RECORD, **second, "additional_sources": [first, previous]}])

    [gift] = combine_json_files(str(tmp_path))

    assert gift["source_page"] == 2
    assert gift["additional_sources"] == [previous, second]


def test_cross_notice_matching_preserves_multiplicity_and_sources(tmp_path):
    original = {**RECORD, "source_document": "A", "gift_description": "Blue-glass vase."}
    repeat = {**RECORD, "source_document": "B", "gift_description": "BLUE  glass vase",
              "estimated_value": "$500", "circumstances": "Other wording."}
    _write(tmp_path / "a.json", [{**original, "source_page": i} for i in (1, 2)])
    _write(tmp_path / "b.json", [{**repeat, "source_page": i} for i in (4, 5, 6)])

    rows = combine_json_files(tmp_path)
    assert [r["source_page"] for r in rows] == [1, 2, 6]
    assert [[s["source_page"] for s in r["additional_sources"]] for r in rows] == [[4], [5], []]


def test_uncertain_matches_remain_separate(tmp_path):
    variants = [
        {"received": "2020"}, {"received": "2020-02-31"}, {"estimated_value": "Unknown"},
        {"name_and_title": "An Agency Employee"}, {"name_and_title": "5 U.S.C. 7342(f)(4)"},
        {"foreign_donor": ""}, {"foreign_donor": "Unknown"},
    ]
    rows = [{**RECORD, **change} for change in variants]
    _write(tmp_path / "a.json", rows)
    _write(tmp_path / "b.json", rows)
    assert len(combine_json_files(tmp_path)) == 2 * len(rows)


def test_different_values_parties_and_dimensions_do_not_merge(tmp_path):
    original = {**RECORD, "gift_description": "1.5 inch pin"}
    _write(tmp_path / "a.json", [original])
    _write(tmp_path / "b.json", [
        {**original, "estimated_value": "505"},
        {**original, "foreign_donor": "Another donor"},
        {**original, "name_and_title": "Another person"},
        {**original, "gift_description": "15 inch pin"},
    ])
    assert len(combine_json_files(tmp_path)) == 5
