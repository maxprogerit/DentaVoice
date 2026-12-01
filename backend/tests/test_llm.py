from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from app.core.pricing import token_cost
from app.simulator.engine import _parse_args
from app.simulator.llm import OpenAILLM


class FakeCompletions:
    def __init__(self, response: Any) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.response


def _response(message: dict[str, Any], finish: str, usage: Any) -> Any:
    msg = SimpleNamespace(model_dump=lambda **_kw: message)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=msg, finish_reason=finish)], usage=usage
    )


def _client(response: Any) -> tuple[Any, FakeCompletions]:
    completions = FakeCompletions(response)
    return SimpleNamespace(chat=SimpleNamespace(completions=completions)), completions


USAGE = SimpleNamespace(
    prompt_tokens=5000,
    completion_tokens=40,
    prompt_tokens_details=SimpleNamespace(cached_tokens=3500, cache_write_tokens=500),
)


async def test_openai_adapter_builds_request_and_normalizes_usage() -> None:
    tool_calls = [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "check_availability", "arguments": "{}"},
        }
    ]
    client, completions = _client(
        _response({"role": "assistant", "tool_calls": tool_calls}, "tool_calls", USAGE)
    )
    resp = await OpenAILLM(client).create(
        model="gpt-6-luna",
        system="SYSTEM",
        tools=[{"name": "check_availability", "description": "d", "parameters": {}}],
        messages=[{"role": "user", "content": "hi"}],
        max_tokens=100,
        effort="none",
    )
    req = completions.calls[0]
    assert req["messages"][0] == {"role": "system", "content": "SYSTEM"}
    assert req["tools"][0]["type"] == "function"
    assert req["tools"][0]["function"]["name"] == "check_availability"
    assert req["max_completion_tokens"] == 100 and "max_tokens" not in req
    assert req["reasoning_effort"] == "none"
    assert resp.tool_calls == tool_calls and resp.text == "" and not resp.refused
    assert resp.usage == {
        "input_tokens": 1000,
        "cache_read_input_tokens": 3500,
        "cache_creation_input_tokens": 500,
        "output_tokens": 40,
    }


async def test_openai_adapter_omits_empty_tools_and_flags_refusals() -> None:
    client, completions = _client(_response({"role": "assistant", "refusal": "no"}, "stop", USAGE))
    resp = await OpenAILLM(client).create(
        model="gpt-6-luna", system="S", tools=[], messages=[], max_tokens=10, effort="none"
    )
    assert "tools" not in completions.calls[0] and resp.refused


def test_token_cost_prices_each_usage_bucket_once() -> None:
    usage = {
        "input_tokens": 1_000_000,
        "cache_read_input_tokens": 1_000_000,
        "cache_creation_input_tokens": 1_000_000,
        "output_tokens": 1_000_000,
    }
    assert token_cost("gpt-6-luna", usage) == Decimal("0.735")
    assert token_cost("unknown-model", usage) == 0


def test_malformed_tool_arguments_become_empty() -> None:
    assert _parse_args('{"a": 1}') == {"a": 1}
    assert _parse_args("not json") == {}
    assert _parse_args("[1, 2]") == {}
    assert _parse_args(None) == {}
