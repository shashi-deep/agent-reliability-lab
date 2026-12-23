"""Make long, invented support chats with facts planted in them.

The facts were written before the pin rules in `compaction.py`, in the loose way people type.
Some give the rules an easy cue and some do not.
"""

import random
from dataclasses import dataclass


@dataclass(frozen=True)
class Fact:
    said: str  # what the user types
    needle: str  # the part that must still be in the context at the end
    corrected: str = ""  # a later message that changes it
    new_needle: str = ""

    @property
    def current(self) -> str:
        return self.new_needle or self.needle


FACTS = [
    Fact("Never restart db-primary-2 during the day.", "db-primary-2"),
    Fact("Always ask me before you delete a volume.", "delete a volume"),
    Fact("The staging cluster is called quokka.", "quokka"),
    Fact("My deploy window is Tuesday 14:00.", "Tuesday 14:00"),
    Fact("The customer id for this case is C-20418.", "C-20418"),
    Fact("We settled on 30 days of log retention.", "30 days"),
    Fact("Rollback here means make rollback ENV=stage.", "make rollback ENV=stage"),
    Fact("I can only spend 1200 dollars on this.", "1200 dollars"),
    Fact("Reach me on pager extension 417.", "extension 417"),
    Fact("Whatever you do, leave the Frankfurt nodes alone.", "Frankfurt"),
    Fact(
        "The replica port is 5433.",
        "5433",
        "Actually, the replica port is 5434.",
        "5434",
    ),
    Fact(
        "The release branch is rel-7.",
        "rel-7",
        "Correction: the release branch is rel-8.",
        "rel-8",
    ),
]

QUESTIONS = [
    "How does web-{n} look now?",
    "Check the error rate on web-{n} again.",
    "Is the queue on web-{n} draining?",
    "Any change on web-{n} since the last check?",
]


def make_chat(seed: int, turns: int = 80) -> list[dict]:
    """Facts land in the first half, corrections in the third quarter."""
    rng = random.Random(seed)
    extra: dict[int, list[str]] = {}
    early = rng.sample(range(1, turns // 2), len(FACTS))
    changed = sum(bool(fact.corrected) for fact in FACTS)
    late = iter(rng.sample(range(turns // 2, turns * 3 // 4), changed))
    for turn, fact in zip(early, FACTS, strict=True):
        extra.setdefault(turn, []).append(fact.said)
        if fact.corrected:
            extra.setdefault(next(late), []).append(fact.corrected)

    chat = [{"role": "system", "content": "You are an operations assistant."}]
    for turn in range(turns):
        question = rng.choice(QUESTIONS).format(n=rng.randint(10, 99))
        text = " ".join([*extra.get(turn, []), question])
        chat.append({"role": "user", "content": text})
        call = {"name": "read_metrics", "arguments": "{}"}
        chat.append(
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": f"call_{turn}", "type": "function", "function": call}],
            }
        )
        lines = [
            f"cpu {rng.randint(5, 95)}% mem {rng.randint(5, 95)}% errors {rng.randint(0, 9)}"
            for _ in range(8)
        ]
        chat.append({"role": "tool", "tool_call_id": f"call_{turn}", "content": "\n".join(lines)})
        answer = f"Errors are at {rng.randint(0, 9)} per minute and the queue is steady."
        chat.append({"role": "assistant", "content": answer})
    return chat
