import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import click
import pytest

from foreign_gifts.pipeline import extract
from foreign_gifts.pipeline.combine import combine_json_files

GIFT = json.loads((Path(__file__).parent / "fixtures/sample_records.json").read_text())[0]


def reply(*gifts):
    return Mock(text=lambda: json.dumps({"gifts": gifts}))


@pytest.fixture
def run_pdf(tmp_path, monkeypatch):
    pdf = tmp_path / "local.pdf"
    pdf.write_bytes(b"test document")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"results": [
        {"document_number": "2024-03129", "pdf_url": "https://example.org/local.pdf"},
    ]}))
    output = tmp_path / "out"
    model = Mock()
    monkeypatch.setattr(extract, "get_model", lambda _: model)
    monkeypatch.setattr(extract, "extract_page_text", lambda page: page)

    def run(pages, responses, **kwargs):
        model.prompt.reset_mock()
        model.prompt.side_effect = responses
        monkeypatch.setattr(extract, "PDF", lambda _: SimpleNamespace(pages=pages, close=lambda: None))
        return extract.extract_directory_or_file(str(pdf), str(output), None, metadata_path=str(manifest), **kwargs)

    return run, model, output / "local.json"


def test_retry_only_failed_pages_and_publish_in_page_order(run_pdf):
    run, model, out = run_pdf
    pages = ["preamble", "Disposition A", "Disposition B", "Disposition C", "Disposition D"]
    with pytest.raises(click.ClickException, match=r"page\(s\) 3"):
        run(pages, [reply(GIFT), RuntimeError("busy"), RuntimeError("failed"), reply(), reply(GIFT)])
    assert not out.exists()
    with pytest.raises(click.ClickException, match="Incomplete extraction"):
        combine_json_files(str(out.parent))

    assert run(pages, [reply(GIFT)]) == 3
    assert model.prompt.call_count == 1
    assert "Disposition B" in model.prompt.call_args.args[0]
    records = json.loads(out.read_text())
    assert [r["source_page"] for r in records] == [2, 3, 5]
    assert all(r["source_document"] == "2024-03129" for r in records)
    assert all(r["source_url"] == "https://example.org/local.pdf" for r in records)
    assert not out.with_suffix(".json.partial").exists()
    assert run(pages, []) == 0
    model.prompt.assert_not_called()


def test_failed_overwrite_keeps_good_output_and_retries_without_overwrite(run_pdf):
    run, model, out = run_pdf
    pages = ["Disposition"]
    run(pages, [reply(GIFT)])
    previous = out.read_bytes()
    with pytest.raises(click.ClickException):
        run(pages, [Mock(text=lambda: "{}"), Mock(text=lambda: "[{}]")], overwrite=True)
    assert out.read_bytes() == previous
    assert run(pages, [reply()]) == 0
    assert model.prompt.call_count == 1
    assert json.loads(out.read_text()) == []
    run(pages, [])
    model.prompt.assert_not_called()


@pytest.mark.parametrize("legacy", ["[]", "[", json.dumps([GIFT])])
def test_legacy_or_corrupt_output_is_reprocessed_with_validated_fallback(run_pdf, legacy):
    run, model, out = run_pdf
    out.parent.mkdir()
    out.write_text(legacy)
    assert run(["Disposition"], [ValueError("unsupported"), Mock(text=lambda: json.dumps([GIFT]))]) == 1
    assert model.prompt.call_count == 2
    assert json.loads(out.read_text())[0]["source_page"] == 1


def test_retry_after_interruption_and_pdf_replacement(run_pdf, tmp_path):
    run, model, out = run_pdf
    pages = ["Disposition A", "Disposition B"]
    with pytest.raises(KeyboardInterrupt):
        run(pages, [reply(GIFT), KeyboardInterrupt()])
    assert not out.exists()
    (tmp_path / "local.pdf").write_bytes(b"different document")
    run(pages, [reply(), reply(GIFT)])
    assert model.prompt.call_count == 2
    assert [r["source_page"] for r in json.loads(out.read_text())] == [2]


def test_header_removal_preserves_gifts_before_another_notice():
    page = Mock()
    page.extract_text.return_value = (
        "11913 Federal Register/Vol. 89, No. 32/Notices\n"
        "GIFT OF TRAVEL: Transportation. Rec’d—3/16/2022.\n"
        "Another notice mentions the Federal Register here."
    )
    text = extract.extract_page_text(page)
    assert text.startswith("GIFT OF TRAVEL")
    assert extract.has_gift_content(text)
    page.apply_ocr.assert_not_called()


def test_malformed_fallback_cannot_be_mistaken_for_an_empty_page(run_pdf):
    run, _, out = run_pdf
    with pytest.raises(click.ClickException):
        run(["Disposition"], [Mock(text=lambda: "{}"), Mock(text=lambda: '{"errors": []}')])
    assert not out.exists()
    assert run(["Disposition"], [reply(GIFT)]) == 1


def test_standalone_pdf_uses_filename_and_never_trusts_model_sources(tmp_path, monkeypatch):
    pdf = tmp_path / "notice.pdf"
    pdf.touch()
    monkeypatch.setattr(extract, "PDF", lambda _: SimpleNamespace(pages=["Disposition"], close=lambda: None))
    monkeypatch.setattr(extract, "extract_page_text", lambda page: page)
    model = Mock()
    model.prompt.return_value = reply({**GIFT, "source_document": "wrong", "source_page": 999})
    [row] = extract.extract_from_pdf(str(pdf), model)
    assert (row["source_document"], row["source_page"], row["source_url"]) == ("notice", 1, None)


def test_pipeline_all_stops_before_publication_and_resumes(tmp_path, monkeypatch):
    from click.testing import CliRunner

    from foreign_gifts.cli import cli
    from foreign_gifts.pipeline import enrich, fetch

    monkeypatch.chdir(tmp_path)
    data = tmp_path / "data"
    pdfs = data / "raw" / "pdfs"
    pdfs.mkdir(parents=True)
    (pdfs / "notice.pdf").write_bytes(b"pdf")
    for extension in ("csv", "json"):
        (data / f"gifts.{extension}").write_text("last good snapshot")
    notice = {"document_number": "A", "pdf_url": "https://example.org/notice.pdf"}
    monkeypatch.setattr(fetch, "fetch_documents", lambda: {"results": [notice]})
    monkeypatch.setattr(extract, "PDF", lambda _: SimpleNamespace(pages=["Disposition"], close=lambda: None))
    monkeypatch.setattr(extract, "extract_page_text", lambda page: page)
    model = Mock()
    model.prompt.side_effect = [RuntimeError("busy"), RuntimeError("busy"), reply(GIFT)]
    monkeypatch.setattr(extract, "get_model", lambda _: model)
    names = Mock()
    names.prompt.return_value = Mock(text=lambda: json.dumps({
        "donor_name": "Donor", "donor_title": "", "donor_country": "",
        "recipient_name": "Recipient", "recipient_title": "",
    }))
    monkeypatch.setattr(enrich, "get_model", lambda _: names)

    runner = CliRunner()
    failed = runner.invoke(cli, ["pipeline", "all"])
    assert failed.exit_code != 0
    assert "notice.pdf failed" in failed.output
    assert not (data / "gifts.db").exists()
    for extension in ("csv", "json"):
        assert (data / f"gifts.{extension}").read_text() == "last good snapshot"
    names.prompt.assert_not_called()

    resumed = runner.invoke(cli, ["pipeline", "all"])
    assert resumed.exit_code == 0, resumed.output
    [row] = json.loads((data / "gifts.json").read_text())
    assert (row["source_document"], row["source_url"], row["source_page"]) == ("A", notice["pdf_url"], 1)
