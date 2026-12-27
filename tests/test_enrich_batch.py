import json
from types import SimpleNamespace as NS

import click
import llm
import pytest

import foreign_gifts.llm_batch as llm_batch
import foreign_gifts.pipeline.enrich as enrich_module
from foreign_gifts.pipeline.enrich import enrich


class FakeBatches:
    """Stands in for client.messages.batches, answering each request with its own prompt."""

    def __init__(self, fail_on=()):
        self.created = []
        self.fail_on = set(fail_on)
        self.interrupt_next_poll = False

    def create(self, requests):
        self.created.append(requests)
        return NS(id=f"batch_{len(self.created)}")

    def retrieve(self, batch_id):
        if self.interrupt_next_poll:
            self.interrupt_next_poll = False
            raise KeyboardInterrupt
        return NS(processing_status="ended")

    def results(self, batch_id):
        requests = self.created[int(batch_id.split("_")[1]) - 1]
        for request in reversed(requests):  # the API doesn't keep request order
            text = request["params"]["messages"][0]["content"][0]["text"]
            if text in self.fail_on:
                result = NS(type="errored", error=NS(error=NS(type="invalid_request_error", message="bad")))
            else:
                fields = request["params"]["output_config"]["format"]["schema"]["properties"]
                payload = json.dumps({f: text if f.endswith("_name") else "" for f in fields})
                content = [NS(type="thinking", thinking=""), NS(type="text", text=payload)]
                result = NS(type="succeeded", message=NS(stop_reason="end_turn", content=content))
            yield NS(custom_id=request["custom_id"], result=result)


@pytest.fixture
def batches(monkeypatch):
    fake = FakeBatches()
    monkeypatch.setattr(llm_batch, "get_client", lambda model: NS(messages=NS(batches=fake)))
    # The real model object, so request building is exercised; nothing is sent.
    monkeypatch.setattr(enrich_module, "get_model", lambda model_id=None: llm.get_model("claude-sonnet-5.6"))
    return fake


@pytest.fixture
def paths(tmp_path):
    return tmp_path / "combined.json", tmp_path / "enriched.json", tmp_path / "enriched.json.batch.json"


def _records(*ids):
    return [{"foreign_donor": f"Donor {i}", "name_and_title": f"Recipient {i}"} for i in ids]


def _sent(requests):
    return {r["params"]["messages"][0]["content"][0]["text"] for r in requests}


def test_batch_enriches_every_record_with_one_request_per_unique_string(batches, paths):
    input_path, output_path, state_path = paths
    input_path.write_text(json.dumps(_records(0, 1, 1)))

    enrich(str(input_path), str(output_path), batch=True)

    assert [len(requests) for requests in batches.created] == [4]
    params = batches.created[0][0]["params"]
    assert params["model"] == "claude-sonnet-5-6"
    assert "extra_body" not in params  # an SDK argument, not an API field
    enriched = json.loads(output_path.read_text())
    assert [r["donor_name"] for r in enriched] == ["Donor 0", "Donor 1", "Donor 1"]
    assert [r["recipient_name"] for r in enriched] == ["Recipient 0", "Recipient 1", "Recipient 1"]
    assert not state_path.exists()


def test_batch_reconnects_instead_of_resubmitting(batches, paths):
    input_path, output_path, state_path = paths
    input_path.write_text(json.dumps(_records(0, 1)))
    batches.interrupt_next_poll = True
    with pytest.raises(KeyboardInterrupt):
        enrich(str(input_path), str(output_path), batch=True)
    assert state_path.exists()

    enrich(str(input_path), str(output_path), batch=True)

    assert len(batches.created) == 1
    assert json.loads(output_path.read_text())[1]["donor_name"] == "Donor 1"


def test_batch_submits_records_added_since_the_saved_batch(batches, paths):
    input_path, output_path, _ = paths
    input_path.write_text(json.dumps(_records(0)))
    batches.interrupt_next_poll = True
    with pytest.raises(KeyboardInterrupt):
        enrich(str(input_path), str(output_path), batch=True)

    input_path.write_text(json.dumps(_records(0, 1)))
    enrich(str(input_path), str(output_path), batch=True)

    assert len(batches.created) == 2
    assert _sent(batches.created[1]) == {"Donor 1", "Recipient 1"}
    assert all(r["donor_name"] for r in json.loads(output_path.read_text()))


def test_batch_failures_are_reported_and_retried_next_run(batches, paths, capsys):
    input_path, output_path, _ = paths
    input_path.write_text(json.dumps(_records(0, 1)))
    batches.fail_on = {"Donor 1"}

    enrich(str(input_path), str(output_path), batch=True)
    assert "1 failed: invalid_request_error: bad" in capsys.readouterr().out
    assert json.loads(output_path.read_text())[1]["donor_name"] == ""

    batches.fail_on = set()
    enrich(str(input_path), str(output_path), batch=True)
    assert _sent(batches.created[1]) == {"Donor 1"}
    assert json.loads(output_path.read_text())[1]["donor_name"] == "Donor 1"


def test_refuses_normal_calls_while_a_batch_is_outstanding(batches, paths):
    input_path, output_path, _ = paths
    input_path.write_text(json.dumps(_records(0)))
    batches.interrupt_next_poll = True
    with pytest.raises(KeyboardInterrupt):
        enrich(str(input_path), str(output_path), batch=True)

    with pytest.raises(click.ClickException, match="--batch"):
        enrich(str(input_path), str(output_path))


def test_batch_rejects_non_claude_models(batches, paths, monkeypatch):
    input_path, output_path, _ = paths
    input_path.write_text(json.dumps(_records(0)))
    monkeypatch.setattr(enrich_module, "get_model", lambda model_id=None: NS(model_id="llama3.2"))

    with pytest.raises(click.ClickException, match="Claude"):
        enrich(str(input_path), str(output_path), batch=True)


@pytest.mark.parametrize("stop_reason", ["max_tokens", "refusal", "schema_enforcement_failed"])
def test_incomplete_responses_count_as_failures(stop_reason):
    message = NS(stop_reason=stop_reason, content=[NS(type="text", text="{}")])
    details, error = llm_batch.parse_result(NS(type="succeeded", message=message))
    assert details is None
    assert stop_reason in error


def test_invalid_successful_batch_item_is_retried(batches, paths, monkeypatch):
    source, out, _ = paths
    source.write_text(json.dumps(_records(0)))
    original = llm_batch.iter_results

    def malformed(client, batch_id):
        for key, details, error in original(client, batch_id):
            yield key, [] if key.startswith("recipient-") else details, error

    with monkeypatch.context() as patch:
        patch.setattr(llm_batch, "iter_results", malformed)
        enrich(str(source), str(out), batch=True)
    assert json.loads(out.read_text())[0]["recipient_name"] == ""
    enrich(str(source), str(out), batch=True)
    assert _sent(batches.created[1]) == {"Recipient 0"}
    assert json.loads(out.read_text())[0]["recipient_name"] == "Recipient 0"


def test_no_blank_successes_in_batch_checkpoint(batches, paths, monkeypatch):
    source, out, _ = paths
    source.write_text(json.dumps(_records(0)))
    original = llm_batch.iter_results

    def blank(client, batch_id):
        for key, details, error in original(client, batch_id):
            yield key, dict.fromkeys(details, "  "), error

    monkeypatch.setattr(llm_batch, "iter_results", blank)
    checkpoint = out.with_suffix(".json.partial.jsonl")
    results = {}
    enrich_module._run_batch([("donor", "Donor 0")], results, checkpoint, paths[2], enrich_module.get_model())
    assert not results and not checkpoint.read_text().strip()


def test_structured_output_tool_response_is_data_only():
    payload = {"recipient_name": "Jane Doe", "recipient_title": "Secretary"}
    tool = NS(type="tool_use", name="output_structured_data", input=payload)
    message = NS(stop_reason="tool_use", content=[NS(type="thinking"), tool])
    result = NS(type="succeeded", message=message)
    assert llm_batch.parse_result(result) == (payload, None)
    for blocks in ([], [tool, tool], [NS(type="tool_use", name="unexpected", input=payload)]):
        message.content = blocks
        details, error = llm_batch.parse_result(result)
        assert details is None and error
