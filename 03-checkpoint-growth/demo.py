"""Measure checkpoint growth in SQLite, then prune it and carry on with the same thread.

uv run python 03-checkpoint-growth/demo.py
"""

import tempfile
from pathlib import Path

from graphs import Delta, Plain, chat_graph, fan_out_graph
from langgraph.checkpoint.sqlite import SqliteSaver
from prune import prune

CONFIG = {"configurable": {"thread_id": "t"}}
TURNS = 100


def mb(size: int) -> str:
    return f"{size / 1_000_000:.2f} MB"


def file_size(path: Path, saver: SqliteSaver) -> int:
    saver.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return path.stat().st_size


def chat(graph, turns: int, **options) -> None:
    for _ in range(turns):
        graph.invoke({"messages": [("user", "How is the disk?")]}, CONFIG, **options)


def growth(folder: Path) -> None:
    print("Default settings: MessagesState-style list, one thread")
    print(f"{'user messages':>13}{'messages':>10}{'text':>10}{'checkpoints':>13}{'file':>11}")
    path = folder / "growth.sqlite"
    with SqliteSaver.from_conn_string(str(path)) as saver:
        graph = chat_graph(saver)
        done = 0
        for target in (25, 50, 100):
            chat(graph, target - done)
            done = target
            messages = graph.get_state(CONFIG).values["messages"]
            text = sum(len(m.content) for m in messages)
            rows = saver.conn.execute("SELECT count(*) FROM checkpoints").fetchone()[0]
            size = mb(file_size(path, saver))
            print(f"{done:>13}{len(messages):>10}{mb(text):>10}{rows:>13}{size:>11}")

        before = graph.get_state(CONFIG).values
        result = prune(saver, "t")
        print(f"\nPrune: kept {result.kept}, deleted {result.deleted} checkpoints")
        print(f"File after prune:  {mb(file_size(path, saver))} (SQLite keeps the free pages)")
        saver.conn.execute("VACUUM")
        print(f"File after VACUUM: {mb(file_size(path, saver))}")
        assert graph.get_state(CONFIG).values == before
        chat(graph, 1)
        after = graph.get_state(CONFIG).values["messages"]
        assert after[: len(before["messages"])] == before["messages"]
        print(f"Next message: thread continues, {len(before['messages'])} -> {len(after)} messages")


def options(folder: Path) -> None:
    print(f"\nFile after {TURNS} user messages, by option")
    runs = [
        ("default", Plain, {}, False),
        ('durability="exit"', Plain, {"durability": "exit"}, False),
        ("DeltaChannel (beta), snapshot every 20", Delta, {}, False),
        ("default, pruned after each message", Plain, {}, True),
    ]
    for i, (label, schema, run, each_turn) in enumerate(runs):
        path = folder / f"option{i}.sqlite"
        with SqliteSaver.from_conn_string(str(path)) as saver:
            graph = chat_graph(saver, schema)
            for _ in range(TURNS):
                chat(graph, 1, **run)
                if each_turn:
                    prune(saver, "t")
            assert len(graph.get_state(CONFIG).values["messages"]) == TURNS * 3
            print(f"  {label:<42}{mb(file_size(path, saver)):>10}")


def resume_after_failure() -> None:
    print("\nA run fails with one of two parallel steps finished. Prune, then resume:")
    for label, clean in [
        ("no prune", lambda saver: None),
        ("this prune", lambda saver: prune(saver, "t")),
        ("prune + empty writes table", empty_writes),
    ]:
        runs = {"slow_export": 0, "flaky": 0}
        with SqliteSaver.from_conn_string(":memory:") as saver:
            graph = fan_out_graph(saver, runs)
            try:
                graph.invoke({"rows": []}, CONFIG)
            except ConnectionError:
                clean(saver)
            rows = graph.invoke(None, CONFIG)["rows"]
        print(f"  {label:<28}slow_export ran {runs['slow_export']} time(s), result {rows}")


def empty_writes(saver: SqliteSaver) -> None:
    """A shortcut that looks safe, because the checkpoint row itself is kept."""
    prune(saver, "t")
    with saver.conn:
        saver.conn.execute("DELETE FROM writes")


def delta_channel() -> None:
    print("\nA DeltaChannel thread with 30 messages, after keeping only the newest checkpoint:")
    for label, clean in [
        ("this prune", lambda saver: prune(saver, "t")),
        ("keep newest row, delete rest", keep_newest_row),
    ]:
        with SqliteSaver.from_conn_string(":memory:") as saver:
            graph = chat_graph(saver, Delta)
            chat(graph, 10)
            clean(saver)
            left = saver.conn.execute("SELECT count(*) FROM checkpoints").fetchone()[0]
            messages = len(graph.get_state(CONFIG).values["messages"])
        print(f"  {label:<30}{left:>3} checkpoints left, {messages:>2} messages load")


def keep_newest_row(saver: SqliteSaver) -> None:
    with saver.conn:
        for table in ("writes", "checkpoints"):
            saver.conn.execute(
                f"DELETE FROM {table} WHERE checkpoint_id < (SELECT max(checkpoint_id) "
                "FROM checkpoints)"
            )


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        growth(Path(folder))
        options(Path(folder))
    resume_after_failure()
    delta_channel()


if __name__ == "__main__":
    main()
