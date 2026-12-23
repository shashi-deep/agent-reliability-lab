"""Play 20 long chats through each strategy and count which planted facts are still there.

uv run python 04-context-compaction/demo.py
"""

from compaction import Summarise, cut_anywhere, cut_at_turns, pin_and_cut, tokens, valid
from conversation import FACTS, make_chat

BUDGET = 2_000
SEEDS = range(20)
STRATEGIES = {
    "cut oldest, anywhere": lambda seed: cut_anywhere,
    "cut oldest, whole turns": lambda seed: cut_at_turns,
    "rewrite summary, keeps 95%": lambda seed: Summarise(0.95, rewrite=True, seed=seed),
    "rewrite summary, keeps 80%": lambda seed: Summarise(0.80, rewrite=True, seed=seed),
    "append summary, keeps 80%": lambda seed: Summarise(0.80, rewrite=False, seed=seed),
    "pin facts by rule": lambda seed: pin_and_cut,
    "pin + append summary, 80%": lambda seed: Summarise(0.80, rewrite=False, pins=True, seed=seed),
}


def play(chat: list[dict], compact, budget: int = BUDGET) -> tuple[list[dict], bool]:
    """Add messages one at a time and compact whenever the next model call would not fit."""
    history: list[dict] = []
    always_valid = True
    for message in chat:
        history.append(message)
        if message["role"] in ("user", "tool") and tokens(history) > budget:
            history = compact(history, budget)
            always_valid = always_valid and valid(history)
    return history, always_valid


def text_of(history: list[dict]) -> str:
    return "\n".join(m["content"] for m in history)


def main() -> None:
    chats = [make_chat(seed) for seed in SEEDS]
    size = sum(map(tokens, chats)) // len(chats)
    print(f"{len(chats)} chats of about {size:,} tokens, window {BUDGET:,} tokens")
    print(f"{len(FACTS)} facts in each, 2 of them corrected later\n")
    print(f"{'strategy':<28}{'facts kept':>11}{'old value left':>16}{'valid history':>15}")
    lost_by_pins = dict.fromkeys((fact.said for fact in FACTS), 0)
    passes = []
    for name, make in STRATEGIES.items():
        kept = stale = accepted = 0
        for seed, chat in zip(SEEDS, chats, strict=True):
            compact = make(seed)
            history, ok = play(chat, compact)
            text = text_of(history)
            accepted += ok
            for fact in FACTS:
                present = fact.current in text
                kept += present
                stale += bool(fact.corrected) and fact.needle in text
                if compact is pin_and_cut:
                    lost_by_pins[fact.said] += not present
            if isinstance(compact, Summarise) and compact.rewrite:
                passes.append(compact.passes)
        share = f"{kept / (len(chats) * len(FACTS)):.0%}"
        old, fine = f"{stale} of {len(chats) * 2}", f"{accepted} of {len(chats)}"
        print(f"{name:<28}{share:>11}{old:>16}{fine:>15}")

    print(f"\nEach chat was summarised {min(passes)} to {max(passes)} times.")
    print("Facts the pin rules never caught:")
    for said, count in lost_by_pins.items():
        if count == len(chats):
            print(f"  {said}")


if __name__ == "__main__":
    main()
