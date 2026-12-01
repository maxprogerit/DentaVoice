"""LLM token prices for cost estimates (USD per million tokens).

Source: OpenAI model page and pricing page for gpt-6-luna, Standard tier, prompts under 272K
tokens (checked 2026-12-01). Re-check at https://developers.openai.com/api/docs/pricing before
relying on these for billing.
"""

from decimal import Decimal
from typing import NamedTuple


class Price(NamedTuple):
    input: Decimal
    cached_input: Decimal
    cache_write: Decimal
    output: Decimal


PRICES_PER_MTOK: dict[str, Price] = {
    "gpt-6-luna": Price(Decimal("0.10"), Decimal("0.01"), Decimal("0.125"), Decimal("0.50")),
}

_ZERO = Price(Decimal(0), Decimal(0), Decimal(0), Decimal(0))


def token_cost(model: str, usage: dict[str, int]) -> Decimal:
    p = PRICES_PER_MTOK.get(model, _ZERO)
    m = Decimal(1_000_000)
    return (
        Decimal(usage.get("input_tokens", 0)) * p.input
        + Decimal(usage.get("cache_read_input_tokens", 0)) * p.cached_input
        + Decimal(usage.get("cache_creation_input_tokens", 0)) * p.cache_write
        + Decimal(usage.get("output_tokens", 0)) * p.output
    ) / m
