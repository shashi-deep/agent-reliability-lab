# Checkpoint growth

Measures how fast LangGraph checkpoints grow in SQLite, and prunes them without breaking the thread.
LangGraph saves a checkpoint at every step, and by default each one holds the full state, so the database
grows with the square of the conversation length. Deleting old rows directly can break a thread, in some
cases without an error.

## Run it

```
uv run python 03-checkpoint-growth/demo.py
uv run pytest 03-checkpoint-growth
```

## Results

```
Default settings: MessagesState-style list, one thread
user messages  messages      text  checkpoints       file
           25        75   0.02 MB          100    2.12 MB
           50       150   0.04 MB          200    7.95 MB
          100       300   0.09 MB          400   30.83 MB

Prune: kept 1, deleted 399 checkpoints
File after prune:  30.83 MB (SQLite keeps the free pages)
File after VACUUM: 0.17 MB
Next message: thread continues, 300 -> 303 messages

File after 100 user messages, by option
  default                                     30.83 MB
  durability="exit"                            7.74 MB
  DeltaChannel (beta), snapshot every 20       1.95 MB
  default, pruned after each message           0.77 MB

A run fails with one of two parallel steps finished. Prune, then resume:
  no prune                    slow_export ran 1 time(s), result ['lookup', 'export', "joined ['export', 'lookup']"]
  this prune                  slow_export ran 1 time(s), result ['lookup', 'export', "joined ['export', 'lookup']"]
  prune + empty writes table  slow_export ran 2 time(s), result ['lookup', 'export', "joined ['export', 'lookup']"]

A DeltaChannel thread with 30 messages, after keeping only the newest checkpoint:
  this prune                     14 checkpoints left, 30 messages load
  keep newest row, delete rest    1 checkpoints left,  0 messages load
```

Twice as many messages take about four times the space. The last two blocks compare the prune with two
simpler deletions. Emptying the `writes` table makes a finished step run again after a failure. Keeping
only the newest row of a `DeltaChannel` thread loses all its messages, and no error is raised.

## How it works

[`prune.py`](prune.py) keeps, for each thread:

1. The newest `keep` checkpoints with their pending writes. LangGraph uses pending writes to know that a
   step has already finished.
2. Older checkpoints that a `DeltaChannel` still needs. The channel stores only changes, so the code walks
   back to the last stored value and keeps that part of the chain.
3. The subgraph calls that belong to a kept checkpoint. Finished calls from older steps are deleted.

Everything happens in one transaction that holds the write lock, so an error leaves the database unchanged.

## Limits

- After a prune with `keep=1` there is no history to go back to. Use a higher `keep` for that.
- `durability="exit"` saves only at the end of a run, so a crash in the middle loses the run.
- Only SQLite is supported. The file shrinks only after [`VACUUM`](https://sqlite.org/lang_vacuum.html), which
  rewrites it and needs free disk space to do so.
- The code reads LangGraph's own tables, so a new version may need changes here. The first test fails once
  `SqliteSaver` has its own `prune`, which should then replace this one.
- Sizes depend on message length. The model messages here have about 430 characters.

## Sources

- [LangGraph docs on checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers): what is
  stored, durability modes, and the warning about pruning delta channels.
- [LangGraph docs on DeltaChannel](https://docs.langchain.com/oss/python/langgraph/pregel).
- `SqliteSaver` 3.2.0 has `delete_thread`, but its `prune` raises `NotImplementedError`. `PostgresSaver` has
  had `prune` since 3.2.0, and its `keep_latest` refuses threads that use a `DeltaChannel`. The rule for
  subgraph calls here follows it. Both were read in the published packages.
- Tested with LangGraph 1.3.6 and langgraph-checkpoint-sqlite 3.2.0.
