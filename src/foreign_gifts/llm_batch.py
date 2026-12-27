"""Anthropic Message Batches support: half price, asynchronous, Claude models only.

The `llm` library has no batch API, so this calls the Anthropic SDK directly.
Request parameters still come from the `llm` model object, so a batched call
sends the same prompt and schema as a normal one.
"""

import json
import time
from collections.abc import Iterator

import anthropic
import click
from llm_anthropic import ClaudeMessages

POLL_SECONDS = 30


def require_claude(model) -> None:
    if not isinstance(model, ClaudeMessages):
        raise click.ClickException(f"--batch only works with Claude models, not {model.model_id}")


def get_client(model) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=model.get_key(), base_url=model.base_url)


def build_request(model, custom_id: str, text: str, system: str, schema) -> dict:
    # model.prompt() is lazy: nothing is sent unless the response is read.
    prompt = model.prompt(text, system=system, schema=schema).prompt
    params = model.build_kwargs(prompt, None)
    # extra_body is how the SDK takes raw API fields; in a batch they sit alongside the rest.
    params.update(params.pop("extra_body", {}))
    return {"custom_id": custom_id, "params": params}


def wait_for_batch(client, batch_id: str) -> None:
    start = time.monotonic()
    while True:
        try:
            if client.messages.batches.retrieve(batch_id).processing_status == "ended":
                return
            status = "still processing"
        except (anthropic.APIConnectionError, anthropic.InternalServerError, anthropic.RateLimitError) as e:
            status = f"couldn't check status, will retry ({type(e).__name__})"
        print(f"  {batch_id}: {status} after {(time.monotonic() - start) / 60:.0f} min", flush=True)
        time.sleep(POLL_SECONDS)


def parse_result(result) -> tuple[dict | None, str | None]:
    """Return (details, None) on success or (None, reason) on failure."""
    if result.type == "errored":
        error = result.error.error
        return None, f"{error.type}: {error.message}"
    if result.type != "succeeded":
        return None, result.type  # canceled or expired
    if result.message.stop_reason == "tool_use":
        # llm-anthropic implements schema responses via a forced tool on
        # models without native structured output. Never execute a tool here.
        calls = [block for block in result.message.content if block.type == "tool_use"]
        if len(calls) != 1 or calls[0].name != "output_structured_data" or not isinstance(calls[0].input, dict):
            return None, "unexpected structured response"
        return calls[0].input, None
    if result.message.stop_reason != "end_turn":
        return None, f"stopped early: {result.message.stop_reason}"
    text = "".join(block.text for block in result.message.content if block.type == "text")
    try:
        return json.loads(text), None
    except json.JSONDecodeError:
        return None, "response was not valid JSON"


def iter_results(client, batch_id: str) -> Iterator[tuple[str, dict | None, str | None]]:
    """Yield (custom_id, details, error) for each request, in no particular order."""
    for item in client.messages.batches.results(batch_id):
        yield item.custom_id, *parse_result(item.result)
