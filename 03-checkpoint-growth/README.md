# 03: Checkpoint growth

LangGraph saves a checkpoint at every step, and by default each one holds the full state. A chat that
grows by a few hundred bytes per message makes a database that grows with the square of its length.
Deleting old rows by hand can then break the thread, sometimes without any error.

This measures the growth in SQLite, prunes it, and checks that threads still resume.

## Run it

```
uv run python 03-checkpoint-growth/demo.py
uv run pytest 03-checkpoint-growth
```

## What happens

```
user messages  messages      text  checkpoints       file
           25        75   0.02 MB          100    2.12 MB
           50       150   0.04 MB          200    7.95 MB
          100       300   0.09 MB          400   30.83 MB

Prune: kept 1, deleted 399 checkpoints
File after prune:  30.83 MB (SQLite keeps the free pages)
File after VACUUM: 0.17 MB
Next message: thread continues, 300 -> 303 messages
```

Twice the messages, about four times the file. The other ways to keep it small:

```
File after 100 user messages, by option
  default                                     30.83 MB
  durability="exit"                            7.74 MB
  DeltaChannel (beta), snapshot every 20       1.95 MB
  default, pruned after each message           0.77 MB
```

Two shortcuts that look safe and are not:

| Situation | This prune | Shortcut |
| --- | --- | --- |
| A run failed with one of two parallel steps finished, then resumes | finished step runs 1 time | also emptying the `writes` table: it runs **2 times** |
| A `DeltaChannel` thread with 30 messages | 30 messages load | keeping only the newest row: **0 messages** load, no error |

## How it works

[`prune.py`](prune.py) keeps, for each thread:

1. The newest `keep` checkpoints, with their pending writes. Pending writes are how LangGraph knows
   that a step already finished.
2. Older checkpoints that a `DeltaChannel` still needs. It stores only changes, so the code walks back
   to the last stored value and keeps that part of the chain.
3. The subgraph calls that belong to a kept checkpoint. Finished calls from old steps go.

It all happens in one transaction that holds the write lock, so an error leaves the database as it was.

## Limits

- After a prune with `keep=1` there is no history to go back to. Use a higher `keep` for that.
- `durability="exit"` saves only at the end of a run, so a crash in the middle loses the run.
- SQLite only. The file shrinks only after [`VACUUM`](https://sqlite.org/lang_vacuum.html), which rewrites it
  and needs free disk space to do so.
- It reads LangGraph's own tables, so a new version may need changes here. The first test fails on the
  day `SqliteSaver` gets its own `prune`. Then use that one.
- Sizes depend on message length. These messages have about 430 characters.

## Sources

- [LangGraph docs on checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers): what is
  stored, durability modes, and the warning about pruning delta channels.
- [LangGraph docs on DeltaChannel](https://docs.langchain.com/oss/python/langgraph/pregel).
- `SqliteSaver` 3.2.0 has `delete_thread`, but `prune` raises `NotImplementedError`. `PostgresSaver` has had
  `prune` since 3.2.0. Its `keep_latest` refuses threads that use a `DeltaChannel`. The rule for subgraph
  calls here follows it. I read both in the published packages.
- Tested with LangGraph 1.3.6 and langgraph-checkpoint-sqlite 3.2.0.
