# agent-reliability-lab

Seven small projects on keeping AI agents and MCP servers reliable. Each one reproduces a real problem,
measures it, and shows a fix with tests.

The models are scripted, so every result repeats and nothing needs an API key. The one exception is a
single recorded run of a small local model in project 02, which is replayed from a file. All
services, orders and facts are invented.

| Project | Problem | What it shows | Result |
| --- | --- | --- | --- |
| [01 Runaway agent guard](01-runaway-agent-guard) | A stuck agent loops until the step limit, which is now 10,007 in LangGraph | Stop on repeated results, tokens, cost, time or steps, with a partial answer | 5,003 model calls without the guard, 6 with it |
| [02 Record and replay testing](02-record-replay-testing) | Tests with canned replies pass even when the agent is broken | Replay a real run and check every request | 6 of 6 edits noticed, against 1 of 6 for canned replies |
| [03 Checkpoint growth](03-checkpoint-growth) | LangGraph checkpoints grow much faster than the chat | Prune SQLite safely, and prove that threads resume | 0.09 MB of text took 30.83 MB, and 0.17 MB after pruning |
| [04 Context compaction](04-context-compaction) | Facts disappear when a long chat is shortened | Compare cutting, summaries and pinned facts (simulation) | Facts kept: 0% cut, 66% rewritten summary, 94% pins and appended summary |
| [05 Multi-agent handoff](05-multi-agent-handoff) | Work is lost, repeated or passed in circles between agents | A checked handoff that is delivered once | Same message twice: 2 refunds before, 1 after |
| [06 MCP session routing](06-mcp-session-routing) | "Session not found" with more than one server process | Round robin, sticky, stateless and explicit IDs, with two real processes | One worker stopped: 5 of 10 baskets right with sticky routing, 10 of 10 with explicit IDs |
| [07 MCP server testkit](07-mcp-server-testkit) | Server faults show up only as odd agent behaviour | Six checks on any local stdio server | 13 of 13 planted faults found, 2 healthy servers pass |

## Run it

You need [uv](https://docs.astral.sh/uv/). Each demo takes less than a minute.

```
uv sync
uv run python 01-runaway-agent-guard/demo.py
uv run pytest 01-runaway-agent-guard
```

Replace the folder name to run another project. `uv run pytest` runs all of them.

## Notes

- Numbers come from the demos, run on Windows 11 with Python 3.11 and the versions in `uv.lock`. CI runs the
  same tests and demos on Ubuntu.
- For each project I removed the fix and checked that the tests fail.
- Every README has a section on limits. These are teaching projects, not packages to install.
