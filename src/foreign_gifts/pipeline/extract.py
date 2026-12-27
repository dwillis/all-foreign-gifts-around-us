"""Extract gift records from Federal Register PDFs using natural-pdf + llm.

Pipeline per page:
  1. Find and exclude the Federal Register running header
  2. Extract clean text from the content region below the header
  3. OCR fallback for scanned / image-only pages
  4. Skip pages with no gift-record content (preamble, other notices)
  5. LLM extraction of all gift records on the page via a Pydantic schema
"""

import hashlib
import json
import sys
from pathlib import Path

import click
from natural_pdf import PDF

from foreign_gifts.llm_client import get_model
from foreign_gifts.models import GiftRecordList
from foreign_gifts.pipeline.corrections import CORRECTIONS, check_notices
from foreign_gifts.pipeline.pdfs import DEFAULT_METADATA, pdf_sources

SYSTEM_PROMPT = (
    "You are extracting foreign gift records from a U.S. Federal Register notice. "
    "Extract ALL tangible gifts and gifts of travel regardless of recipient title. "
    "Prefix the description of travel expenses with 'TRAVEL: ' even when only the table heading identifies travel. "
    "Dates must be in yyyy-mm-dd format. "
    "estimated_value must be a numeric dollar amount only — no dollar sign, no commas (e.g. '1200.00'). "
    "If a field is absent from the text, use an empty string. "
    "Skip preamble, legal boilerplate, and non-gift content. "
    "Return only actual gift records."
)

# Markers that distinguish gift-data pages from preamble / other notices
GIFT_MARKERS = ["Rec'd", "Rec’d", "Est. Value", "Disposition", "Excellency", "Majesty", "Honorable"]


def _without_header(text: str) -> str:
    # A second notice can mention the Federal Register below the gifts table.
    # Cropping below a match anywhere on the page can discard the whole table.
    first, _, rest = text.partition("\n")
    return rest if "Federal Register" in first and "Vol." in first else text


def extract_page_text(page) -> str:
    """Extract text from a page, stripping the Federal Register running header."""
    text = _without_header(page.extract_text() or "")

    # OCR fallback: scanned or image-only pages produce very short text
    if len(text.strip()) < 50:
        page.apply_ocr()
        text = _without_header(page.extract_text() or "")

    return text


def has_gift_content(text: str) -> bool:
    """Return True if the page likely contains gift records (not just preamble)."""
    return any(marker in text for marker in GIFT_MARKERS)


def parse_gifts_from_text(text: str, model) -> list[dict]:
    """Return validated gifts, distinguishing an empty page from a failed call."""
    prompt = f"Extract all foreign gift records from this Federal Register page:\n\n{text}"
    try:
        response = model.prompt(prompt, system=SYSTEM_PROMPT, schema=GiftRecordList)
        parsed = GiftRecordList.model_validate_json(response.text())
    except Exception as primary_err:
        print(f"    [schema extraction failed: {primary_err}; trying fallback]", file=sys.stderr)
        fallback_prompt = (
            prompt
            + "\n\nReturn a JSON array. Each element must have exactly these keys: "
            "name_and_title, gift_description, received, estimated_value, "
            "disposition, foreign_donor, circumstances."
        )
        response = model.prompt(fallback_prompt, system=SYSTEM_PROMPT)
        raw = response.text().strip()
        if raw.startswith("```") and raw.endswith("```"):
            raw = raw.partition("\n")[2][:-3]
        parsed = GiftRecordList(gifts=json.loads(raw))

    return [gift.model_dump() for gift in parsed.gifts]


def _atomic_write(path: Path, data) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(path)


def extract_from_pdf(
    pdf_path: str, model, *, source: dict | None = None, checkpoint: Path | None = None
) -> list[dict]:
    """Resume successful pages in PDF order. Never return a partial document."""
    source = source or {"source_document": Path(pdf_path).stem, "source_url": None}
    pages = {}
    state = {"pages": pages}
    if checkpoint is not None:
        digest = hashlib.sha256(Path(pdf_path).read_bytes()).hexdigest()
        state["sha256"] = digest
        if checkpoint.exists():
            saved = json.loads(checkpoint.read_text())
            if saved["sha256"] == digest:
                pages.update(saved["pages"])
        _atomic_write(checkpoint, state)

    records = []
    failures = []
    pdf = PDF(pdf_path)
    try:
        for number, page in enumerate(pdf.pages, start=1):
            key = str(number)
            if key not in pages:
                try:
                    text = extract_page_text(page)
                    gifts = parse_gifts_from_text(text, model) if has_gift_content(text) else []
                except Exception as exc:
                    print(f"  page {number} failed: {exc}", file=sys.stderr)
                    failures.append(key)
                    continue
                pages[key] = gifts
                if checkpoint is not None:
                    _atomic_write(checkpoint, state)
                print(f"  page {number}: {len(gifts)} record(s)", file=sys.stderr)

            records.extend({**gift, **source, "source_page": number} for gift in pages[key])
    finally:
        pdf.close()

    if failures:
        raise click.ClickException(
            f"{Path(pdf_path).name} failed on page(s) {', '.join(failures)}. "
            "Run extract again to retry the failed pages."
        )
    return records


def process_pdf(pdf_path: str, output_path: str, model, *, source: dict | None = None) -> int:
    """Publish a document only after every page succeeds."""
    print(f"Processing {Path(pdf_path).name} ...")
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    checkpoint = out.with_suffix(".json.partial")
    records = extract_from_pdf(pdf_path, model, source=source, checkpoint=checkpoint)
    _atomic_write(out, records)
    # Legacy [] files may represent failures. Only trust a new empty result.
    empty = out.with_suffix(".json.empty")
    if not records:
        empty.touch()
    else:
        empty.unlink(missing_ok=True)
    checkpoint.unlink()
    print(f"  -> {len(records)} records written to {output_path}")
    return len(records)


def _complete(out: Path, source: dict) -> bool:
    if not out.exists() or out.with_suffix(".json.partial").exists():
        return False
    try:
        records = json.loads(out.read_text())
    except json.JSONDecodeError:
        return False
    if records == []:
        return out.with_suffix(".json.empty").exists()
    return isinstance(records, list) and all(
        isinstance(r, dict)
        and r.get("source_page")
        and r.get("source_document") == source["source_document"]
        and (not source["source_url"] or r.get("source_url") == source["source_url"])
        for r in records
    )


def extract_directory_or_file(
    pdf_path: str,
    output_dir: str,
    model_id: str | None,
    overwrite: bool = False,
    metadata_path: str = DEFAULT_METADATA,
) -> int:
    """Extract gift records from a single PDF or every PDF in a directory."""
    pdf_path = Path(pdf_path)
    output_dir = Path(output_dir)
    sources = pdf_sources(metadata_path) if Path(metadata_path).exists() else {}

    if pdf_path.is_dir():
        pdfs = sorted(pdf_path.glob("*.pdf"))
    elif pdf_path.is_file():
        pdfs = [pdf_path]
    else:
        raise FileNotFoundError(f"{pdf_path} is not a file or directory")

    check_notices(metadata_path, {sources.get(pdf.name, {}).get("source_document", pdf.stem) for pdf in pdfs})
    total = 0
    model = None
    for pdf in pdfs:
        out = output_dir / f"{pdf.stem}.json"
        source = sources.get(pdf.name, {"source_document": pdf.stem, "source_url": None})
        if source["source_document"] in CORRECTIONS:
            print(f"Skipping {pdf.name} (reviewed correction applied during combine)")
            continue
        if overwrite:
            out.with_suffix(".json.partial").unlink(missing_ok=True)
        elif _complete(out, source):
            print(f"Skipping {pdf.name} (complete; use --overwrite to force)")
            continue
        if model is None:
            model = get_model(model_id)
        total += process_pdf(str(pdf), str(out), model, source=source)

    return total
