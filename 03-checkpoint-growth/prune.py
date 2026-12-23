"""Delete old checkpoints from a LangGraph SQLite database without breaking the thread.

`SqliteSaver` 3.2.0 has `delete_thread`, but its `prune` raises NotImplementedError. This keeps, for
each thread:

* the newest `keep` checkpoints of every namespace, with their pending writes
* any older checkpoints a `DeltaChannel` still needs to rebuild its value
* the subgraph calls that belong to a kept root checkpoint
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from langgraph.checkpoint.sqlite import SqliteSaver


@dataclass(frozen=True)
class Pruned:
    kept: int
    deleted: int


def prune(saver: SqliteSaver, thread_id: str, keep: int = 1) -> Pruned:
    if keep < 1:
        raise ValueError("keep must be at least 1; use delete_thread to remove a thread")
    saver.setup()
    # BEGIN IMMEDIATE stops other processes from writing between the read and the delete.
    with saver.lock, saver.conn as conn:
        conn.execute("BEGIN IMMEDIATE")
        threads: dict[str, dict[str, tuple[str | None, dict]]] = {}
        rows = conn.execute(
            "SELECT checkpoint_ns, checkpoint_id, parent_checkpoint_id, metadata FROM checkpoints "
            "WHERE thread_id = ? ORDER BY checkpoint_ns, checkpoint_id DESC",
            (thread_id,),
        )
        for ns, checkpoint_id, parent, metadata in rows:
            threads.setdefault(ns, {})[checkpoint_id] = (parent, json.loads(metadata or "{}"))

        root = threads.get("", {})
        kept_root = set(list(root)[:keep])
        kept = deleted = 0
        for ns, checkpoints in threads.items():
            newest = list(checkpoints)[:keep]
            if ":" in ns:  # one call of a subgraph; it goes when its root checkpoint goes
                caller = checkpoints[newest[0]][1].get("parents", {}).get("")
                if caller in root and caller not in kept_root:
                    newest = []
            keep_ids = set(newest)
            for checkpoint_id in newest:
                keep_ids |= delta_ancestors(saver, conn, thread_id, ns, checkpoint_id, checkpoints)
            drop = [(thread_id, ns, c) for c in checkpoints if c not in keep_ids]
            for table in ("writes", "checkpoints"):
                conn.executemany(
                    f"DELETE FROM {table} "
                    "WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?",
                    drop,
                )
            conn.executemany(  # the oldest kept checkpoint must not point at a deleted parent
                "UPDATE checkpoints SET parent_checkpoint_id = NULL "
                "WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?",
                [(thread_id, ns, c) for c in keep_ids if checkpoints[c][0] not in keep_ids],
            )
            kept += len(keep_ids)
            deleted += len(drop)
    return Pruned(kept, deleted)


def delta_ancestors(saver, conn, thread_id, ns, checkpoint_id, checkpoints) -> set[str]:
    """Walk back from a checkpoint until every DeltaChannel has found a stored value."""

    def load(cid: str) -> dict:
        row = conn.execute(
            "SELECT type, checkpoint FROM checkpoints "
            "WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?",
            (thread_id, ns, cid),
        ).fetchone()
        return saver.serde.loads_typed(row)

    counters = checkpoints[checkpoint_id][1].get("counters_since_delta_snapshot", {})
    if not counters:
        return set()
    head = load(checkpoint_id)
    missing = {c for c in counters if c in head["channel_versions"]} - set(head["channel_values"])
    needed: set[str] = set()
    parent = checkpoints[checkpoint_id][0]
    while missing and parent in checkpoints:
        needed.add(parent)
        missing -= set(load(parent)["channel_values"])
        parent = checkpoints[parent][0]
    return needed
