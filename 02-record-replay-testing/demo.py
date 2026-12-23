"""Replay one real recording against the agent, then against six edited versions of it.

uv run python 02-record-replay-testing/demo.py
"""

import json
import time
from pathlib import Path

from agent import DESCRIPTIONS, QUESTION, SYSTEM, Agent
from tape import Divergence, OrderOnly, Player

TAPE = Path(__file__).parent / "tapes" / "checkout.json"
EDITS = {
    "system prompt loses a sentence": Agent(system=SYSTEM.split(" Then")[0]),
    "tool description shortened": Agent(
        descriptions={**DESCRIPTIONS, "recent_deploys": "Deploys."}
    ),
    "a tool is removed": Agent(descriptions={"get_alert": DESCRIPTIONS["get_alert"]}),
    "tool results cut to 40 characters": Agent(max_result_chars=40),
    "service names get a -prod suffix": Agent(service_suffix="-prod"),
    "step limit lowered to 2": Agent(max_model_calls=2),
}


def replay(agent: Agent) -> str:
    """The test to keep: same requests in the same order, all of them, and the same answer."""
    with Player(TAPE) as player:
        return agent.run(QUESTION, player)


def order_only(agent: Agent) -> bool:
    """The shortcut: recorded replies in order, then compare only the final answer."""
    recorded = json.loads(TAPE.read_text("utf-8"))["events"][-1]["response"]["content"]
    try:
        return agent.run(QUESTION, OrderOnly(TAPE)) == recorded
    except StopIteration:
        return False


def main() -> None:
    recorded_ms = sum(e["took_ms"] for e in json.loads(TAPE.read_text("utf-8"))["events"])
    began = time.perf_counter()
    answer = replay(Agent())
    took = (time.perf_counter() - began) * 1000
    print(f"Unchanged agent: replay passes in {took:.1f} ms (recording took {recorded_ms:,} ms)")
    print(f"Answer: {answer}\n")

    print(f"{'edit to the agent':<36}{'order-only test':<18}matching replay")
    reports = {}
    for name, agent in EDITS.items():
        shortcut = "passes" if order_only(agent) else "FAILS"
        try:
            replay(agent)
            strict = "passes"
        except Divergence as error:
            reports[name] = str(error)
            strict = "FAILS at " + reports[name].split(",")[0].split(":")[0]
        print(f"{name:<36}{shortcut:<18}{strict}")

    for name in ("tool results cut to 40 characters", "step limit lowered to 2"):
        print(f"\n{name}:\n{reports[name]}")


if __name__ == "__main__":
    main()
