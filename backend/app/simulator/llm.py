"""Thin LLM interface so the simulator and evals can run against OpenAI or a scripted fake.

Conversation state uses the OpenAI Chat Completions message format as plain JSON dicts
({"role": "user" | "assistant" | "tool", ...}), so it can be persisted (encrypted) between HTTP
turns and replayed unchanged. The system prompt is passed separately and prepended here.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, cast

import openai


@dataclass
class LLMResponse:
    # The assistant message as it goes back into the conversation:
    # {"role": "assistant", "content": str | None, "tool_calls": [...]?, "refusal": str?}
    message: dict[str, Any]
    finish_reason: str
    usage: dict[str, int] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return str(self.message.get("content") or "").strip()

    @property
    def tool_calls(self) -> list[dict[str, Any]]:
        return list(self.message.get("tool_calls") or [])

    @property
    def refused(self) -> bool:
        return bool(self.message.get("refusal")) or self.finish_reason == "content_filter"


class LLMError(Exception):
    """The model call failed (network, rate limit, 5xx). Safe to log: carries no prompt text."""


class LLM(Protocol):
    async def create(
        self,
        *,
        model: str,
        system: str,
        tools: list[dict[str, Any]],
        messages: list[dict[str, Any]],
        max_tokens: int,
        effort: str,
    ) -> LLMResponse: ...


def as_openai_tools(functions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """agent/tools/*.json hold function definitions {name, description, parameters}."""
    return [{"type": "function", "function": f} for f in functions]


class OpenAILLM:
    def __init__(self, client: openai.AsyncOpenAI | None = None) -> None:
        # Credentials come from the environment (OPENAI_API_KEY).
        self._client = client or openai.AsyncOpenAI(max_retries=2, timeout=30.0)

    async def create(
        self,
        *,
        model: str,
        system: str,
        tools: list[dict[str, Any]],
        messages: list[dict[str, Any]],
        max_tokens: int,
        effort: str,
    ) -> LLMResponse:
        kwargs: dict[str, Any] = {}
        if tools:  # an empty tools list is rejected by the API
            kwargs["tools"] = as_openai_tools(tools)
            kwargs["parallel_tool_calls"] = False  # one action per step keeps bookings simple
        try:
            resp = await self._client.chat.completions.create(
                model=model,
                # The system prompt + tools are a stable prefix per clinic and call, so OpenAI's
                # automatic prompt caching applies to every turn after the first.
                messages=cast(Any, [{"role": "system", "content": system}, *messages]),
                # GPT-6 models take max_completion_tokens (max_tokens is rejected).
                max_completion_tokens=max_tokens,
                reasoning_effort=cast(Any, effort),
                **kwargs,
            )
        except openai.BadRequestError as exc:
            raise LLMError(f"bad request ({exc.status_code})") from exc
        except openai.AuthenticationError as exc:
            raise LLMError("authentication failed: set OPENAI_API_KEY") from exc
        except openai.RateLimitError as exc:
            raise LLMError("rate limited") from exc
        except openai.APIStatusError as exc:
            raise LLMError(f"API error {exc.status_code}") from exc
        except openai.APIConnectionError as exc:
            raise LLMError("connection error") from exc
        if not resp.choices:
            raise LLMError("empty response")
        choice = resp.choices[0]
        msg = choice.message.model_dump(mode="json", exclude_none=True)
        message: dict[str, Any] = {"role": "assistant", "content": msg.get("content")}
        if msg.get("tool_calls"):
            message["tool_calls"] = msg["tool_calls"]
        if msg.get("refusal"):
            message["refusal"] = msg["refusal"]
        return LLMResponse(message, str(choice.finish_reason or ""), _usage(resp.usage))


def _usage(u: Any) -> dict[str, int]:
    """Normalize to the keys stored on calls.cost_breakdown and priced in app.core.pricing.
    prompt_tokens includes cached and cache-write tokens; split them so each is priced once."""
    if u is None:
        return {}
    details = u.prompt_tokens_details
    cached = int(getattr(details, "cached_tokens", 0) or 0)
    written = int(getattr(details, "cache_write_tokens", 0) or 0)
    return {
        "input_tokens": max(int(u.prompt_tokens or 0) - cached - written, 0),
        "cache_read_input_tokens": cached,
        "cache_creation_input_tokens": written,
        "output_tokens": int(u.completion_tokens or 0),
    }


class ScriptedLLM:
    """Test double: returns responses produced by a function of the conversation so far."""

    def __init__(self, script: Callable[[list[dict[str, Any]]], LLMResponse]) -> None:
        self.script = script
        self.requests: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> LLMResponse:
        self.requests.append(kwargs)
        return self.script(kwargs["messages"])


def text(t: str) -> LLMResponse:
    return LLMResponse(
        {"role": "assistant", "content": t}, "stop", {"input_tokens": 100, "output_tokens": 20}
    )


def tool_call(name: str, args: dict[str, Any], call_id: str, preface: str = "") -> LLMResponse:
    message: dict[str, Any] = {
        "role": "assistant",
        "content": preface or None,
        "tool_calls": [
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
        ],
    }
    return LLMResponse(message, "tool_calls", {"input_tokens": 100, "output_tokens": 20})


def refusal() -> LLMResponse:
    return LLMResponse(
        {"role": "assistant", "content": None, "refusal": "I can't help with that."}, "stop"
    )
