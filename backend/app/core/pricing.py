"""LLM token prices for cost estimates (USD per million tokens).

Source: Anthropic model table in the claude-api reference (cached 2026-11-03). Re-check at
https://platform.claude.com/docs/en/about-claude/pricing before relying on these for billing.
Cache reads bill at 0.1x input, cache writes (5 min TTL) at 1.25x input.
"""

from decimal import Decimal

PRICES_PER_MTOK: dict[str, tuple[Decimal, Decimal]] = {
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "claude-sonnet-5-5": (Decimal("2.00"), Decimal("10.00")),
    "claude-opus-5-5": (Decimal("4.00"), Decimal("20.00")),
}


def token_cost(model: str, usage: dict[str, int]) -> Decimal:
    inp, out = PRICES_PER_MTOK.get(model, (Decimal(0), Decimal(0)))
    m = Decimal(1_000_000)
    return (
        Decimal(usage.get("input_tokens", 0)) * inp
        + Decimal(usage.get("cache_read_input_tokens", 0)) * inp * Decimal("0.1")
        + Decimal(usage.get("cache_creation_input_tokens", 0)) * inp * Decimal("1.25")
        + Decimal(usage.get("output_tokens", 0)) * out
    ) / m
