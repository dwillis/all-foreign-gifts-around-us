import json
import threading

import pytest

import foreign_gifts.pipeline.enrich as enrich_module
from foreign_gifts.pipeline.enrich import enrich

RECORD_A = {
    "name_and_title": "The Honorable Jane Doe, Secretary of State",
    "gift_description": "Vase",
    "received": "2020-01-01",
    "estimated_value": "500.00",
    "disposition": ["Transferred to NARA"],
    "foreign_donor": "His Excellency John Smith, Prime Minister of Testland",
    "circumstances": "Non-acceptance would cause embarrassment to donor and U.S. Government",
}

RECORD_B = {**RECORD_A, "gift_description": "Sword"}


class FakeResponse:
    def __init__(self, text):
        self._text = text

    def text(self):
        return self._text


class FakeModel:
    def __init__(self):
        self.calls = 0

    def prompt(self, prompt, system=None, schema=None):
        self.calls += 1
        if schema is not None and schema.__name__ == "DonorDetails":
            payload = {"donor_name": "John Smith", "donor_title": "Prime Minister", "donor_country": "Testland"}
        else:
            payload = {"recipient_name": "Jane Doe", "recipient_title": "Secretary of State"}
        return FakeResponse(json.dumps(payload))


def _patch_model(monkeypatch, fake_model):
    monkeypatch.setattr(enrich_module, "get_model", lambda model_id=None: fake_model)


def test_enrich_calls_llm_once_per_unique_string(tmp_path, monkeypatch):
    fake_model = FakeModel()
    _patch_model(monkeypatch, fake_model)

    input_path = tmp_path / "combined.json"
    output_path = tmp_path / "enriched.json"
    input_path.write_text(json.dumps([RECORD_A, RECORD_B]))

    enrich(str(input_path), str(output_path))

    assert fake_model.calls == 2  # both records share one donor and one recipient string
    enriched = json.loads(output_path.read_text())
    assert enriched[0]["donor_name"] == "John Smith"
    assert enriched[0]["recipient_name"] == "Jane Doe"
    assert enriched[1]["donor_name"] == "John Smith"
    assert enriched[1]["recipient_name"] == "Jane Doe"


def test_enrich_skips_previously_enriched_records(tmp_path, monkeypatch):
    fake_model = FakeModel()
    _patch_model(monkeypatch, fake_model)

    input_path = tmp_path / "combined.json"
    output_path = tmp_path / "enriched.json"
    input_path.write_text(json.dumps([RECORD_A, RECORD_B]))
    enrich(str(input_path), str(output_path))
    assert fake_model.calls == 2

    record_c = {**RECORD_A, "gift_description": "Painting"}
    input_path.write_text(json.dumps([RECORD_A, RECORD_B, record_c]))
    enrich(str(input_path), str(output_path))

    assert fake_model.calls == 4  # only record_c's donor + recipient calls were made
    enriched = json.loads(output_path.read_text())
    assert len(enriched) == 3
    assert all(r["donor_name"] == "John Smith" for r in enriched)


def test_enrich_retries_previously_failed_records(tmp_path, monkeypatch):
    output_path = tmp_path / "enriched.json"
    input_path = tmp_path / "combined.json"
    input_path.write_text(json.dumps([RECORD_A]))

    # A previous run that failed left empty strings for donor/recipient fields.
    failed_previous = [{**RECORD_A, "donor_name": "", "donor_title": "", "donor_country": "",
                         "recipient_name": "", "recipient_title": ""}]
    output_path.write_text(json.dumps(failed_previous))

    fake_model = FakeModel()
    _patch_model(monkeypatch, fake_model)

    enrich(str(input_path), str(output_path))

    assert fake_model.calls == 2  # retried instead of reusing the empty failure result
    enriched = json.loads(output_path.read_text())
    assert enriched[0]["donor_name"] == "John Smith"


def _distinct_records(n):
    return [{**RECORD_A, "foreign_donor": f"Donor {i}", "name_and_title": f"Recipient {i}"} for i in range(n)]


class EchoModel:
    """Returns the prompt as the name, optionally raising for some prompts."""

    def __init__(self, fail_on=None, error=RuntimeError):
        self.prompts = []
        self.fail_on = fail_on
        self.error = error

    def prompt(self, prompt, system=None, schema=None):
        self.prompts.append(prompt)
        if prompt == self.fail_on:
            raise self.error("boom")
        if schema.__name__ == "DonorDetails":
            payload = {"donor_name": prompt, "donor_title": "", "donor_country": ""}
        else:
            payload = {"recipient_name": prompt, "recipient_title": ""}
        return FakeResponse(json.dumps(payload))


def test_enrich_assigns_parallel_results_to_the_right_records(tmp_path, monkeypatch):
    _patch_model(monkeypatch, EchoModel())
    input_path, output_path = tmp_path / "combined.json", tmp_path / "enriched.json"
    records = _distinct_records(30)
    input_path.write_text(json.dumps(records))

    enrich(str(input_path), str(output_path), workers=8)

    for original, result in zip(records, json.loads(output_path.read_text()), strict=True):
        assert result["donor_name"] == original["foreign_donor"]
        assert result["recipient_name"] == original["name_and_title"]


def test_enrich_runs_calls_in_parallel(tmp_path, monkeypatch):
    barrier = threading.Barrier(2, timeout=5)

    class BarrierModel(EchoModel):
        def prompt(self, *args, **kwargs):
            barrier.wait()  # breaks unless two calls are in flight together
            return super().prompt(*args, **kwargs)

    _patch_model(monkeypatch, BarrierModel())
    input_path, output_path = tmp_path / "combined.json", tmp_path / "enriched.json"
    input_path.write_text(json.dumps([RECORD_A]))

    enrich(str(input_path), str(output_path), workers=2)

    assert json.loads(output_path.read_text())[0]["donor_name"] == RECORD_A["foreign_donor"]


def test_enrich_resumes_after_interruption(tmp_path, monkeypatch):
    input_path, output_path = tmp_path / "combined.json", tmp_path / "enriched.json"
    input_path.write_text(json.dumps(_distinct_records(5)))

    interrupted = EchoModel(fail_on="Donor 3", error=KeyboardInterrupt)
    _patch_model(monkeypatch, interrupted)
    with pytest.raises(KeyboardInterrupt):
        enrich(str(input_path), str(output_path), workers=1)
    assert not output_path.exists()  # never leaves a half-enriched output for later stages

    checkpoint = tmp_path / "enriched.json.partial.jsonl"
    saved = [json.loads(line)["text"] for line in checkpoint.read_text().splitlines() if line]
    assert saved
    with checkpoint.open("a") as f:
        f.write('{"kind": "donor", "te')  # a line cut off by a crash

    resumed = EchoModel()
    _patch_model(monkeypatch, resumed)
    enrich(str(input_path), str(output_path), workers=1)

    assert not set(saved) & set(resumed.prompts)
    assert len(saved) + len(resumed.prompts) == 10
    assert all(r["donor_name"] and r["recipient_name"] for r in json.loads(output_path.read_text()))
    assert not checkpoint.exists()


def test_enrich_continues_past_a_failed_call(tmp_path, monkeypatch, capsys):
    _patch_model(monkeypatch, EchoModel(fail_on="Donor 1"))
    input_path, output_path = tmp_path / "combined.json", tmp_path / "enriched.json"
    input_path.write_text(json.dumps(_distinct_records(3)))

    enrich(str(input_path), str(output_path))

    enriched = json.loads(output_path.read_text())
    assert [r["donor_name"] for r in enriched] == ["Donor 0", "", "Donor 2"]
    out = capsys.readouterr().out
    assert "donor extraction failed for 'Donor 1': boom" in out
    assert "6/6" in out


def test_enrich_waits_and_retries_when_rate_limited(tmp_path, monkeypatch):
    class RateLimited(Exception):
        status_code = 429

    class BusyModel(EchoModel):
        def prompt(self, prompt, **kwargs):
            if self.prompts.count(prompt) < 2:
                self.prompts.append(prompt)
                raise RateLimited("slow down")
            return super().prompt(prompt, **kwargs)

    monkeypatch.setattr(enrich_module, "BACKOFF_SECONDS", 0)
    fake_model = BusyModel()
    _patch_model(monkeypatch, fake_model)
    input_path, output_path = tmp_path / "combined.json", tmp_path / "enriched.json"
    input_path.write_text(json.dumps([RECORD_A]))

    enrich(str(input_path), str(output_path))

    assert len(fake_model.prompts) == 6  # two rate-limited tries, then success, for each string
    assert json.loads(output_path.read_text())[0]["donor_name"] == RECORD_A["foreign_donor"]


def test_invalid_responses_and_malformed_checkpoints_are_retried(tmp_path, monkeypatch):
    class InvalidDonor(FakeModel):
        def prompt(self, prompt, **kwargs):
            if prompt == RECORD_A["foreign_donor"]:
                return FakeResponse('{"donor_name": "missing other fields"}')
            return super().prompt(prompt, **kwargs)

    source, out = tmp_path / "combined.json", tmp_path / "enriched.json"
    source.write_text(json.dumps([RECORD_A]))
    checkpoint = tmp_path / "enriched.json.partial.jsonl"
    checkpoint.write_text(json.dumps({"kind": "donor", "text": RECORD_A["foreign_donor"], "details": []}))
    _patch_model(monkeypatch, InvalidDonor())
    enrich(str(source), str(out))
    [row] = json.loads(out.read_text())
    assert row["donor_name"] == "" and row["recipient_name"] == "Jane Doe"

    model = FakeModel()
    _patch_model(monkeypatch, model)
    enrich(str(source), str(out))
    assert model.calls == 1
    assert json.loads(out.read_text())[0]["donor_name"] == "John Smith"


def test_bad_cached_field_and_blank_checkpoint_retry_only_the_failed_side(tmp_path, monkeypatch):
    source, out = tmp_path / "combined.json", tmp_path / "enriched.json"
    source.write_text(json.dumps([RECORD_A]))
    out.write_text(json.dumps([
        None, {"foreign_donor": []},
        {**RECORD_A, "recipient_title": "Secretary", "recipient_name": "Jane Doe",
         "donor_name": ["invalid"], "donor_country": "Testland"},
    ]))
    checkpoint = tmp_path / "enriched.json.partial.jsonl"
    checkpoint.write_text(json.dumps({
        "kind": "donor", "text": RECORD_A["foreign_donor"],
        "details": {"donor_name": "   ", "donor_title": "", "donor_country": ""},
    }))
    model = EchoModel()
    _patch_model(monkeypatch, model)
    enrich(str(source), str(out))
    assert model.prompts == [RECORD_A["foreign_donor"]]
    [row] = json.loads(out.read_text())
    assert row["recipient_title"] == "Secretary" and row["donor_name"] == RECORD_A["foreign_donor"]


def test_anonymous_and_statutory_placeholders_skip_calls_and_ignore_stale_results(tmp_path, monkeypatch):
    source, out = tmp_path / "combined.json", tmp_path / "enriched.json"
    rows = [
        {**RECORD_A, "name_and_title": "An Agency Employee"},
        {**RECORD_B, "name_and_title": "5 U.S.C. §7342(f)(4), as amended", "foreign_donor": "50 U.S.C. 403–(1)(i)"},
    ]
    source.write_text(json.dumps(rows))
    out.write_text(json.dumps([{**r, "donor_country": "Testland", "recipient_name": "Jane Doe"} for r in rows]))
    monkeypatch.setattr(enrich_module, "get_model", lambda _: pytest.fail("no model needed"))
    enrich(str(source), str(out))
    anonymous, redacted = json.loads(out.read_text())
    assert anonymous["recipient_title"] == "Agency Employee"
    for row in (anonymous, redacted):
        assert row["recipient_name"] == row["donor_name"] == row["donor_country"] == ""
    assert redacted["recipient_title"] == ""


def test_blank_responses_never_enter_checkpoint(tmp_path):
    class EmptyModel:
        def prompt(self, prompt, system, schema):
            return FakeResponse(json.dumps({field: "  " for field in schema.model_fields}))

    checkpoint = tmp_path / "calls.jsonl"
    results = {}
    enrich_module._run_calls([("donor", "name"), ("recipient", "other")], results, checkpoint, EmptyModel(), 1)
    assert not results and not checkpoint.read_text().strip()
