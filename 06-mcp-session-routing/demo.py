"""Run the same shopping trips against two MCP workers behind a proxy, in different setups.

uv run python 06-mcp-session-routing/demo.py
"""

import asyncio
import logging

from cluster import play_all

OLD, NEW = "legacy", "2026-07-28"
SETUPS = {
    "sessions, round robin": {"mode": OLD},
    "sessions, sticky": {"mode": OLD, "sticky": True},
    "stateless_http, round robin": {"mode": OLD, "stateless": True},
    "2026-07-28 + basket id": {"mode": NEW, "handles": True},
}


async def main() -> None:
    logging.disable(logging.WARNING)
    rows = [(label, stop) for stop in (False, True) for label in SETUPS]
    rows.remove(("sessions, round robin", True))  # already broken with both workers up
    scores = await play_all([{**SETUPS[label], "stop_one": stop} for label, stop in rows])
    shown = None
    for (label, stop), score in zip(rows, scores, strict=True):
        if stop != shown:
            shown = stop
            print("\nWorker B stops halfway" if stop else "Both workers stay up")
            print(f"{'setup':<30}{'calls ok':>10}{'baskets right':>15}{'sessions':>10}   by worker")
        calls = f"{score.calls_ok}/{score.calls}"
        baskets = f"{score.baskets_ok}/{score.baskets}"
        split = " ".join(f"{name}={n}" for name, n in sorted(score.workers.items()))
        print(f"{label:<30}{calls:>10}{baskets:>15}{score.sessions:>10}   {split}")
        for error, count in score.errors.most_common(2):
            print(f"    {count} x {error}")


if __name__ == "__main__":
    asyncio.run(main())
