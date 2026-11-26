"""Thin LLM interface so the simulator and evals can run against Claude or a scripted fake.

Content blocks are kept as plain JSON dicts so conversations can be persisted (encrypted) between
HTTP turns and replayed unchanged, which preserved thinking requires.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, cast

import anthropic


@dataclass
class LLMResponse:
    content: list[dict[str, Any]]
    stop_reason: str
    usage: dict[str, int] = field(default_factory=dict)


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


class AnthropicLLM:
    def __init__(self, client: anthropic.AsyncAnthropic | None = None) -> None:
        # Credentials come from the environment (ANTHROPIC_API_KEY or an `ant auth login` profile).
        self._client = client or anthropic.AsyncAnthropic(max_retries=2, timeout=30.0)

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
        try:
            resp = await self._client.messages.create(
                model=model,
                max_tokens=max_tokens,
                # System + tools are stable per clinic and call: cache them.
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                tools=cast(Any, tools),
                messages=cast(Any, messages),
                output_config=cast(Any, {"effort": effort}),
            )
        except anthropic.BadRequestError as exc:
            raise LLMError(f"bad request ({exc.status_code})") from exc
        except anthropic.AuthenticationError as exc:
            raise LLMError("authentication failed: set ANTHROPIC_API_KEY") from exc
        except anthropic.RateLimitError as exc:
            raise LLMError("rate limited") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"API error {exc.status_code}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError("connection error") from exc
        u = resp.usage
        return LLMResponse(
            content=[b.model_dump(mode="json", exclude_none=True) for b in resp.content],
            stop_reason=str(resp.stop_reason or ""),
            usage={
                "input_tokens": u.input_tokens or 0,
                "output_tokens": u.output_tokens or 0,
                "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
                "cache_creation_input_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0,
            },
        )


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
        [{"type": "text", "text": t}], "end_turn", {"input_tokens": 100, "output_tokens": 20}
    )


def tool_call(name: str, args: dict[str, Any], call_id: str, preface: str = "") -> LLMResponse:
    content: list[dict[str, Any]] = [{"type": "text", "text": preface}] if preface else []
    content.append({"type": "tool_use", "id": call_id, "name": name, "input": args})
    return LLMResponse(content, "tool_use", {"input_tokens": 100, "output_tokens": 20})
