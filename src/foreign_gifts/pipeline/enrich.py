"""Enrich combined gift records with structured donor/recipient details via LLM.

Incremental: a record is skipped and its previous result reused if
`output_path` already has a matching record with that detail filled in, so
re-running this stage after new PDFs are extracted only calls the LLM for
genuinely new records (or ones that failed to extract last time).

Each distinct donor/recipient string is sent once per run, several at a time.
Results are appended to `<output_path>.partial.jsonl` as they arrive, so an
interrupted run picks up where it left off; `output_path` itself is only
written once the run is complete.

With `batch=True` the calls go through Anthropic's Message Batches API instead
(half price, usually done within an hour). The batch ID is kept in
`<output_path>.batch.json` until its results are collected, so an interrupted
run reconnects to the same batch rather than paying for a new one.
"""

import hashlib
import json
import os
import random
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import click
from pydantic import ValidationError

from foreign_gifts import llm_batch
from foreign_gifts.llm_client import get_model
from foreign_gifts.models import DonorDetails, RecipientDetails
from foreign_gifts.pipeline.anonymize import anonymous_employee, is_withheld

DONOR_SYSTEM_PROMPT = (
    "Extract the donor name (without honorifics), title, and country from the "
    "provided foreign_donor string."
)
RECIPIENT_SYSTEM_PROMPT = (
    "Extract the recipient name (without honorifics) and title from the "
    "provided name_and_title string. If an organization alone received the gift, "
    "use its full printed name as recipient_name and leave recipient_title blank."
)

# Reuse enrichment only for unchanged raw inputs. Dispositions and citations
# can change without affecting the name and title prompts.
IDENTITY_FIELDS = [
    "name_and_title",
    "gift_description",
    "received",
    "estimated_value",
    "foreign_donor",
    "circumstances",
]

DONOR_FIELDS = ["donor_name", "donor_title", "donor_country"]
RECIPIENT_FIELDS = ["recipient_name", "recipient_title"]

DEFAULT_WORKERS = 3
RATE_LIMIT_STATUSES = {429, 529}  # rate limited, API overloaded
MAX_ATTEMPTS = 7
BACKOFF_SECONDS = 2  # doubles each attempt, up to MAX_BACKOFF_SECONDS
MAX_BACKOFF_SECONDS = 60
PROGRESS_INTERVAL_SECONDS = 10


def _identity_key(record: dict) -> tuple:
    return tuple(record.get(field) for field in IDENTITY_FIELDS)


def _load_previous(output_path: str) -> dict[tuple, dict]:
    path = Path(output_path)
    if not path.exists():
        return {}
    try:
        previous = json.loads(path.read_text())
    except json.JSONDecodeError:
        return {}
    if not isinstance(previous, list):
        return {}
    valid = {}
    for row in previous:
        if not isinstance(row, dict) or not all(isinstance(row.get(k, ""), str) for k in IDENTITY_FIELDS):
            continue
        details = valid.setdefault(_identity_key(row), {})
        for kind, (_, fields, _) in KINDS.items():
            # Legacy caches sometimes omit blank fields. Validate each side
            # independently so a bad donor does not invalidate the recipient.
            values = {field: row.get(field, "") for field in fields}
            try:
                details[kind] = BATCH_SPECS[kind][1].model_validate(values).model_dump()
            except ValidationError:
                continue
    return valid


def extract_donor_details(foreign_donor: str, model) -> dict:
    response = model.prompt(foreign_donor, system=DONOR_SYSTEM_PROMPT, schema=DonorDetails)
    return DonorDetails.model_validate_json(response.text()).model_dump()


def extract_recipient_details(name_and_title: str, model) -> dict:
    response = model.prompt(name_and_title, system=RECIPIENT_SYSTEM_PROMPT, schema=RecipientDetails)
    return RecipientDetails.model_validate_json(response.text()).model_dump()


# kind -> (source field, fields to fill in, extraction function)
KINDS = {
    "donor": ("foreign_donor", DONOR_FIELDS, extract_donor_details),
    "recipient": ("name_and_title", RECIPIENT_FIELDS, extract_recipient_details),
}

# kind -> (system prompt, schema), for building batch requests
BATCH_SPECS = {
    "donor": (DONOR_SYSTEM_PROMPT, DonorDetails),
    "recipient": (RECIPIENT_SYSTEM_PROMPT, RecipientDetails),
}


def _load_checkpoint(path: Path) -> dict[tuple[str, str], dict]:
    if not path.exists():
        return {}
    results = {}
    for line in path.read_text().splitlines():
        try:
            entry = json.loads(line)
            kind, text = entry["kind"], entry["text"]
            details = BATCH_SPECS[kind][1].model_validate(entry["details"])
            if isinstance(text, str):
                results[(kind, text)] = details.model_dump()
        except (ValueError, KeyError, TypeError):
            continue  # Truncated or invalid results must be requested again.
    return results


def _checkpoint_line(kind: str, text: str, details: dict) -> str:
    return json.dumps({"kind": kind, "text": text, "details": details}) + "\n"


def _extract_with_backoff(kind: str, text: str, model, stop: threading.Event, kinds: dict = KINDS) -> dict:
    """Extract details, waiting and retrying when the API says to slow down."""
    for attempt in range(MAX_ATTEMPTS):
        try:
            return kinds[kind][2](text, model)
        except Exception as e:
            if getattr(e, "status_code", None) not in RATE_LIMIT_STATUSES or attempt == MAX_ATTEMPTS - 1:
                raise
            delay = min(BACKOFF_SECONDS * 2**attempt, MAX_BACKOFF_SECONDS)
            if stop.wait(delay * random.uniform(0.5, 1)):
                raise  # the run is shutting down


def _run_calls(
    pending: list[tuple[str, str]], results: dict, checkpoint: Path, model, workers: int,
    kinds: dict = KINDS, stage: str = "Enrich",
) -> None:
    """Extract every (kind, text) in `pending`, adding to `results` and `checkpoint`."""
    total = len(pending)
    failed = 0
    start = last_report = time.monotonic()
    print(f"{stage}: {total} LLM call(s) to make, {workers} at a time", flush=True)

    stop = threading.Event()
    executor = ThreadPoolExecutor(max_workers=workers)
    try:
        with checkpoint.open("a") as f:
            f.write("\n")  # so a line cut off by a crash can't swallow the next one
            futures = {
                executor.submit(_extract_with_backoff, kind, text, model, stop, kinds): (kind, text)
                for kind, text in pending
            }
            for done, future in enumerate(as_completed(futures), start=1):
                kind, text = futures[future]
                try:
                    details = future.result()
                except Exception as e:
                    failed += 1
                    print(f"  [{kind} extraction failed for {text!r}: {e}]", flush=True)
                else:
                    results[(kind, text)] = details
                    f.write(_checkpoint_line(kind, text, details))
                    f.flush()

                now = time.monotonic()
                if done == total or now - last_report >= PROGRESS_INTERVAL_SECONDS:
                    last_report = now
                    minutes_left = (now - start) / done * (total - done) / 60
                    print(
                        f"  {done}/{total} ({done / total:.0%}), {failed} failed, ~{minutes_left:.0f} min left",
                        flush=True,
                    )
    except KeyboardInterrupt:
        print(f"\nInterrupted. Progress is saved in {checkpoint}; run the same command to resume.", flush=True)
        raise
    finally:
        stop.set()
        executor.shutdown(cancel_futures=True)


def _custom_id(kind: str, text: str) -> str:
    """A stable ID, so results can be matched up even after a restart."""
    return f"{kind}-{hashlib.sha256(text.encode()).hexdigest()[:40]}"


def _run_batch(
    pending: list[tuple[str, str]], results: dict, checkpoint: Path, state: Path, model,
    specs: dict = BATCH_SPECS, stage: str = "Enrich",
) -> None:
    """Like _run_calls, but through the Batches API."""
    llm_batch.require_claude(model)
    client = llm_batch.get_client(model)
    todo = {_custom_id(kind, text): (kind, text) for kind, text in pending}

    while todo:
        reconnecting = state.exists()
        if reconnecting:
            batch_id = json.loads(state.read_text())["batch_id"]
            print(f"{stage}: reconnecting to {batch_id}", flush=True)
        else:
            requests = [
                llm_batch.build_request(model, custom_id, text, *specs[kind])
                for custom_id, (kind, text) in todo.items()
            ]
            batch_id = client.messages.batches.create(requests=requests).id
            state.write_text(json.dumps({"batch_id": batch_id}))
            print(f"{stage}: submitted {len(requests)} call(s) as {batch_id}", flush=True)

        try:
            llm_batch.wait_for_batch(client, batch_id)
        except KeyboardInterrupt:
            print(f"\nStopped waiting, but {batch_id} is still running. Run the same command to collect it.", flush=True)
            raise

        succeeded = 0
        errors = Counter()
        with checkpoint.open("a") as f:
            f.write("\n")
            for custom_id, details, error in llm_batch.iter_results(client, batch_id):
                key = todo.pop(custom_id, None)
                if key is None:
                    continue  # already collected, or no longer in the input
                if not error:
                    try:
                        details = BATCH_SPECS[key[0]][1].model_validate(details).model_dump()
                    except ValidationError:
                        error = f"invalid {key[0]} response"
                if error:
                    errors[error] += 1
                else:
                    succeeded += 1
                    results[key] = details
                    f.write(_checkpoint_line(*key, details))
        state.unlink()

        print(f"  {succeeded} succeeded, {errors.total()} failed", flush=True)
        for error, count in errors.most_common():
            print(f"  {count} failed: {error}", flush=True)
        if not reconnecting:
            break  # everything was submitted; only a saved batch can leave newer records over


def enrich(
    input_path: str = "data/interim/combined.json",
    output_path: str = "data/interim/enriched.json",
    model_id: str | None = None,
    workers: int = DEFAULT_WORKERS,
    batch: bool = False,
) -> str:
    records = json.loads(Path(input_path).read_text())
    previous = _load_previous(output_path)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    checkpoint = Path(f"{output_path}.partial.jsonl")
    batch_state = Path(f"{output_path}.batch.json")
    results = _load_checkpoint(checkpoint)
    if results:
        print(f"Enrich: resuming with {len(results)} result(s) from {checkpoint}")

    needed = []  # (record, kind, text) for everything not reusable from output_path
    for record in records:
        prior = previous.get(_identity_key(record), {})
        for kind, (source, fields, _) in KINDS.items():
            text = record.get(source) or ""
            if not text.strip() or is_withheld(text) or (kind == "donor" and anonymous_employee(record)):
                record.update(dict.fromkeys(fields, ""))
            elif kind == "recipient" and anonymous_employee(record):
                record.update(recipient_name="", recipient_title="Agency Employee")
            elif kind in prior:
                record.update(prior[kind])
            else:
                needed.append((record, kind, text))

    # dict.fromkeys dedupes while keeping record order
    pending = [key for key in dict.fromkeys((kind, text) for _, kind, text in needed) if key not in results]
    if pending:
        # Resolved once up front, so a bad model ID stops the run immediately.
        model = get_model(model_id)
        if batch:
            _run_batch(pending, results, checkpoint, batch_state, model)
        elif batch_state.exists():
            raise click.ClickException(
                f"A batch is still outstanding. Collect it with --batch, or delete {batch_state} to ignore it."
            )
        else:
            _run_calls(pending, results, checkpoint, model, workers)

    for record, kind, text in needed:
        details = results.get((kind, text), {})
        record.update({field: details.get(field, "") for field in KINDS[kind][1]})

    tmp = Path(f"{output_path}.tmp")
    tmp.write_text(json.dumps(records, indent=2))
    os.replace(tmp, out)
    checkpoint.unlink(missing_ok=True)

    donor_calls = sum(kind == "donor" for kind, _ in pending)
    print(
        f"Enrich: {donor_calls} donor + {len(pending) - donor_calls} recipient LLM call(s) "
        f"for {len(records)} records; the rest reused"
    )
    return str(out)
