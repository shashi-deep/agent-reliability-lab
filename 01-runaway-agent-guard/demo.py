"""Run agents that get stuck in different ways, first without the guard and then with it.

uv run python 01-runaway-agent-guard/demo.py
"""

import time

from agent_graph import build
from guard import Limits, Price
from langgraph.errors import GraphRecursionError
from scenarios import (
    ScriptedModel,
    always_new,
    hanging_tool,
    healthy,
    rephrasing,
    same_call,
    start,
    tools,
    two_step_cycle,
)

LIMITS = Limits(model_calls=20, tokens=20_000, cost_usd=0.02, seconds=2, stale_results=3)
GUARDED = {
    "same call for ever": same_call,
    "two calls in a cycle": two_step_cycle,
    "rephrases the question": rephrasing,
    "always a new result": always_new,
    "tool that hangs 30 s": hanging_tool,
    "healthy, polls a job": healthy,
}


def without_guard(config: dict) -> tuple[ScriptedModel, str]:
    model = ScriptedModel(same_call)
    try:
        build(model, tools(), None).invoke(start(), config)
    except GraphRecursionError:
        return model, "GraphRecursionError, no answer"
    return model, "answered"


def main() -> None:
    print("No guard, an agent that repeats one call (example price: $1 in / $4 out per 1M tokens)")
    print(f"{'recursion_limit':<18}{'model calls':>12}{'tokens':>15}{'cost':>12}   ended with")
    for label, config in [
        ("25 (old default)", {"recursion_limit": 25}),
        ("default today", {}),
    ]:
        model, ended = without_guard(config)
        cost = Price().of(model.input_tokens, model.output_tokens)
        total = model.input_tokens + model.output_tokens
        print(f"{label:<18}{model.calls:>12,}{total:>15,}{f'${cost:,.4f}':>12}   {ended}")

    print(f"\nWith the guard: {LIMITS}")
    print(f"{'agent':<24}{'model calls':>12}{'tokens':>9}{'seconds':>9}   ended with")
    answers = {}
    for label, choose in GUARDED.items():
        model = ScriptedModel(choose)
        began = time.perf_counter()
        state = build(model, tools(), LIMITS).invoke(start())
        took = time.perf_counter() - began
        answers[label] = state["messages"][-1].content
        total = model.input_tokens + model.output_tokens
        ended = state["stop"] or "a normal answer"
        print(f"{label:<24}{model.calls:>12}{total:>9,}{took:>9.1f}   {ended}")

    print("\nWhat the user gets from the first agent:")
    print(answers["same call for ever"])


if __name__ == "__main__":
    main()
