"""Chat with the agent in the terminal (the default dev loop; no voice minutes spent).

    uv run python -m app.simulator.cli --clinic bright-smile [--language es]

Needs ANTHROPIC_API_KEY (or an `ant auth login` profile) and a seeded database.
Type /end to finish the call; the call then appears in the dashboard with outcome and summary.
"""

import argparse
import asyncio
import sys

from sqlalchemy import text

from app.agent.definition import get_definition
from app.db.session import get_session
from app.simulator.engine import Simulator
from app.simulator.llm import AnthropicLLM


async def main(slug: str, language: str | None) -> None:
    async for session in get_session():
        clinic_id = await session.scalar(text("SELECT dv_clinic_by_slug(:s)"), {"s": slug})
    if clinic_id is None:
        sys.exit(f"Unknown clinic '{slug}'. Run: uv run python -m app.seed")
    sim = Simulator(get_definition(), AnthropicLLM())
    started = await sim.start(clinic_id, language)
    print(f"[call {started.call_id}]\nAGENT: {started.greeting}")
    while True:
        try:
            line = (await asyncio.to_thread(input, "YOU: ")).strip()
        except (EOFError, KeyboardInterrupt):
            line = "/end"
        if line == "/end":
            await sim.end(clinic_id, started.call_id)
            print("[call ended]")
            return
        if not line:
            continue
        turn = await sim.say(clinic_id, started.call_id, line)
        tools = ", ".join(f"{t['name']}{'' if t['ok'] else ' (error)'}" for t in turn.tool_calls)
        print(
            f"AGENT: {turn.reply}\n  [{turn.latency_ms} ms{'; tools: ' + tools if tools else ''}"
            f"{'; FORCED by rule ' + turn.forced_by_rule if turn.forced_by_rule else ''}]"
        )
        if turn.ended:
            print("[call ended by agent]")
            return


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--clinic", default="bright-smile")
    p.add_argument("--language", default=None)
    a = p.parse_args()
    asyncio.run(main(a.clinic, a.language))
