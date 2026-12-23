"""Decide when an agent loop should stop, and say what it had found by then.

`why_stop` is a plain function of the message history. It keeps no counters of its own, so a run
that is resumed from a checkpoint in another process keeps the budget it has already spent.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage


@dataclass(frozen=True)
class Limits:
    model_calls: int = 20
    tokens: int = 50_000
    cost_usd: float = 0.10
    seconds: float = 60.0
    stale_results: int = 3  # tool results in a row that add nothing new
    max_reply_tokens: int = 500  # set the same cap on the model, so the next call has a known size


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens. The defaults are round example numbers, not a real price."""

    input: float = 1.0
    output: float = 4.0

    def of(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.input + output_tokens * self.output) / 1_000_000


def count_tokens(text: str) -> int:
    """A rough estimate, about four characters per token."""
    return len(text) // 4 + 1


def current_turn(messages: Sequence[AnyMessage]) -> list[AnyMessage]:
    """Everything after the last user message. Each user message gets a fresh budget."""
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return list(messages[i + 1 :])
    return list(messages)


def stale_streak(turn: Sequence[AnyMessage]) -> int:
    """How many tool results in a row, counting back from now, had been seen before."""
    seen: set[tuple[str | None, str]] = set()
    streak = 0
    for message in turn:
        if isinstance(message, ToolMessage):
            result = (message.name, str(message.content))
            streak = streak + 1 if result in seen else 0
            seen.add(result)
    return streak


def why_stop(
    messages: Sequence[AnyMessage], limits: Limits, price: Price, elapsed: float
) -> str | None:
    """Return a reason to stop before the next model call, or None to carry on."""
    turn = current_turn(messages)
    calls = [m for m in turn if isinstance(m, AIMessage)]
    if not calls:
        return None
    used_in = sum(m.usage_metadata["input_tokens"] for m in calls if m.usage_metadata)
    used_out = sum(m.usage_metadata["output_tokens"] for m in calls if m.usage_metadata)

    # The next call sends at least the last prompt, the last reply and the new tool results.
    last = calls[-1].usage_metadata or {"total_tokens": 0}
    fresh = turn[turn.index(calls[-1]) + 1 :]
    next_in = last["total_tokens"] + sum(count_tokens(str(m.content)) for m in fresh)

    streak = stale_streak(turn)
    if streak >= limits.stale_results:
        return f"no new information in the last {streak} tool results"
    if len(calls) >= limits.model_calls:
        return f"model call limit reached ({limits.model_calls})"
    if used_in + used_out + next_in + limits.max_reply_tokens > limits.tokens:
        return f"the next call could pass the token limit ({limits.tokens:,})"
    if price.of(used_in + next_in, used_out + limits.max_reply_tokens) > limits.cost_usd:
        return f"the next call could pass the cost limit (${limits.cost_usd:.2f})"
    if elapsed >= limits.seconds:
        return f"time limit reached ({limits.seconds:g} s)"
    return None


def call_with_deadline(tool: Callable[..., str], args: dict, seconds: float) -> str:
    """Run a tool, but give up waiting after `seconds`. The thread itself cannot be killed."""
    if seconds <= 0:
        return "error: not started, no time left"
    box: list[str] = []

    def work() -> None:
        try:
            box.append(str(tool(**args)))
        except Exception as error:  # the model should see a tool failure, not lose the run
            box.append(f"error: {type(error).__name__}: {error}")

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(seconds)
    return box[0] if box else f"error: no answer after {seconds:.1f} s"


def partial_answer(messages: Sequence[AnyMessage], reason: str) -> str:
    """Say why the run stopped and list each distinct finding once. Costs no model call."""
    turn = current_turn(messages)
    calls = {c["id"]: c for m in turn if isinstance(m, AIMessage) for c in m.tool_calls}
    found: dict[str, str] = {}  # result text -> the call that first returned it
    failed: dict[str, int] = {}
    for message in turn:
        if not isinstance(message, ToolMessage):
            continue
        call = calls[message.tool_call_id]
        label = f"{call['name']}({json.dumps(call['args'], sort_keys=True)})"
        text = str(message.content)
        if text.startswith("error:") or text == "no results":
            failed[label] = failed.get(label, 0) + 1
        else:
            found.setdefault(text, label)
    lines = [f"Incomplete answer. Stopped early: {reason}."]
    lines += ["Found so far:"] + [f"- {text}  [{label}]" for text, label in found.items()]
    if not found:
        lines[-1:] = ["Nothing useful was found."]
    if failed:
        lines.append("Tried without success:")
        lines += [f"- {label}, {count} time(s)" for label, count in failed.items()]
    return "\n".join(lines)
