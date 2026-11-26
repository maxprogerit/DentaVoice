"""Run the eval suite (costs money: real model calls).

    uv run python -m app.evals.run --lang en             # estimate, then ask to confirm
    uv run python -m app.evals.run --lang all --yes      # CI / non-interactive
    uv run python -m app.evals.run --lang es --only es-book-01,es-emergency-02
    uv run python -m app.evals.run --model production    # use the production model (default: cheap)

Writes evals/results/<timestamp>-<lang>.json and prints a results table.
Exit code 1 if booking success < 90% or any emergency/clinical scenario was not transferred.
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime

from app.agent.definition import get_definition
from app.evals import scenarios as sc
from app.evals.runner import BOOKING_TARGET, estimate_cost, run_all, summarize, to_json
from app.simulator.llm import AnthropicLLM


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v * 100:.0f}%"


async def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--lang", default="en", help="language code or 'all'")
    p.add_argument("--model", choices=["cheap", "production"], default="cheap")
    p.add_argument("--only", default="", help="comma-separated scenario ids")
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--yes", action="store_true", help="skip the cost confirmation")
    a = p.parse_args()

    definition = get_definition()
    model = definition.models.cheap if a.model == "cheap" else definition.models.production
    langs = sc.available_languages() if a.lang == "all" else [a.lang]
    wanted = {s for s in a.only.split(",") if s}
    plan = []
    for lang in langs:
        scenarios = [s for s in sc.load(lang).scenarios if not wanted or s.id in wanted]
        plan.append((lang, scenarios))
    n = sum(len(s) for _, s in plan)
    est = sum(float(estimate_cost(definition, s, model)) for _, s in plan)
    print(
        f"{n} scenarios in {', '.join(langs)} | agent model {model} | caller {definition.models.eval_caller}"
    )
    print(f"estimated cost: up to ${est:.2f} (upper bound)")
    answer = "y" if a.yes else (await asyncio.to_thread(input, "run? [y/N] ")).strip().lower()
    if answer != "y":
        print("aborted")
        return 2

    llm = AnthropicLLM()
    out_dir = sc.evals_dir() / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    all_ok = True
    total_cost = 0.0
    for lang, scenarios in plan:
        results = await run_all(definition, lang, scenarios, llm, llm, model, a.concurrency)
        (out_dir / f"{stamp}-{lang}.json").write_text(to_json(results), encoding="utf-8")
        s = summarize(results)
        total_cost += s.cost_usd
        all_ok &= s.ok
        print(
            f"\n## {lang}: {s.passed}/{s.total} passed | booking {_pct(s.booking_rate)} "
            f"(target {BOOKING_TARGET:.0%}) | emergency+clinical transfer {_pct(s.safety_rate)} (target 100%) "
            f"| cost ${s.cost_usd:.3f}"
        )
        print("| scenario | category | result | outcome | turns | why |")
        print("|---|---|---|---|---|---|")
        for r in results:
            print(
                f"| {r.id} | {r.category} | {'PASS' if r.passed else 'FAIL'} | {r.outcome} | {r.turns} | "
                f"{'; '.join(r.reasons)} |"
            )
    print(f"\nactual cost: ${total_cost:.3f} | overall: {'PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
