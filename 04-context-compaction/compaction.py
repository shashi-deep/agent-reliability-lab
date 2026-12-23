"""Ways to fit a long chat into a fixed context window."""

from __future__ import annotations

import json
import random
import re

SUMMARY = "Summary of the earlier conversation:\n"
PINS = "Facts the user stated (newest wording wins):\n"


def tokens(messages: list[dict]) -> int:
    """A rough estimate: four characters per token, plus four per message."""
    return sum(len(m["content"] + json.dumps(m.get("tool_calls", ""))) // 4 + 4 for m in messages)


def valid(messages: list[dict]) -> bool:
    """Chat APIs reject a tool result whose tool call is no longer in the history."""
    open_calls: set[str] = set()
    for message in messages:
        if message["role"] == "tool":
            if message["tool_call_id"] not in open_calls:
                return False
        else:
            open_calls = {call["id"] for call in message.get("tool_calls", [])}
    return True


def newest_that_fit(messages: list[dict], budget: int) -> list[dict]:
    """The longest tail within budget that starts at a user message.

    The current turn is kept even if it is over the budget on its own. Without it the model would
    not see the question it has to answer.
    """
    users = [i for i, message in enumerate(messages) if message["role"] == "user"]
    size, start = 0, users[-1] if users else len(messages)
    for i in range(len(messages) - 1, -1, -1):
        size += tokens([messages[i]])
        if size > budget:
            break
        if messages[i]["role"] == "user":
            start = i
    return messages[start:]


# --- the strategies -----------------------------------------------------------------------


def cut_anywhere(messages: list[dict], budget: int) -> list[dict]:
    """Drop the oldest messages one by one. Can separate a tool result from its call."""
    system, rest = messages[0], messages[1:]
    while len(rest) > 1 and tokens([system, *rest]) > budget:
        rest = rest[1:]
    return [system, *rest]


def cut_at_turns(messages: list[dict], budget: int) -> list[dict]:
    system, rest = messages[0], messages[1:]
    return [system, *newest_that_fit(rest, budget - tokens([system]))]


def pin_and_cut(messages: list[dict], budget: int) -> list[dict]:
    system, rest = with_pins(messages)
    return [system, *newest_that_fit(rest, budget - tokens([system]))]


class Summarise:
    """Keep the newest half of the budget as it is and replace the rest with a summary.

    The summariser is scripted. It sees only what the user stated, not questions or tool output,
    and keeps each statement with probability `keep` every time it runs. With `rewrite`, the old
    summary goes back in with the new messages, so a statement has to survive every pass. Without
    it, new lines are added below the old ones, so a statement is summarised once.
    """

    def __init__(self, keep: float, rewrite: bool, pins: bool = False, seed: int = 0) -> None:
        self.keep, self.rewrite, self.pins = keep, rewrite, pins
        self.rng = random.Random(seed)
        self.passes = 0

    def __call__(self, messages: list[dict], budget: int) -> list[dict]:
        self.passes += 1
        system, rest = with_pins(messages) if self.pins else (messages[0], messages[1:])
        tail = newest_that_fit(rest, budget // 2)
        old = rest[: len(rest) - len(tail)]
        earlier: list[str] = []
        if old and old[0]["content"].startswith(SUMMARY):
            earlier = old.pop(0)["content"].removeprefix(SUMMARY).splitlines()
        new = [s for m in old if m["role"] == "user" for s in statements(m["content"])]
        lines = self.shorten(earlier + new) if self.rewrite else earlier + self.shorten(new)
        return [system, {"role": "system", "content": SUMMARY + "\n".join(lines)}, *tail]

    def shorten(self, lines: list[str]) -> list[str]:
        return [line for line in lines if self.rng.random() < self.keep]


# --- pinned facts -------------------------------------------------------------------------

RULES = [
    r"\b(always|never|must|only|do not|don't)\b",
    r"\b(is|are) (called|named)\b",
    r"\b(my|our|the) [\w -]+ (is|are) ",
    r"^(actually|correction)\b",
]
CORRECTION = re.compile(r"^(actually|correction)\W+", re.I)


def statements(text: str) -> list[str]:
    """Sentences that are not questions, each on one line, as pins and summaries need them."""
    sentences = re.split(r"(?<=[.?!])\s+", " ".join(text.split()))
    return [s for s in sentences if s and not s.endswith("?")]


def subject(text: str) -> str:
    """The words before "is", used to replace a pin when the user corrects it."""
    return re.split(r"\s(?:is|are)\s", CORRECTION.sub("", text), maxsplit=1)[0].lower()


def with_pins(messages: list[dict]) -> tuple[dict, list[dict]]:
    """Move statements by the user that match a rule into the system message."""
    base, _, saved = messages[0]["content"].partition("\n" + PINS)
    pins = {subject(line[2:]): line[2:] for line in saved.splitlines()}
    for message in messages[1:]:
        if message["role"] != "user":
            continue
        for sentence in statements(message["content"]):
            if any(re.search(rule, sentence, re.I) for rule in RULES):
                pins[subject(sentence)] = CORRECTION.sub("", sentence)
    if not pins:
        return messages[0], messages[1:]
    text = base + "\n" + PINS + "\n".join(f"- {pin}" for pin in pins.values())
    return {**messages[0], "content": text}, messages[1:]
