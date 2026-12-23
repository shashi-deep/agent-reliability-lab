# agent-reliability-lab

Guards, tests and recovery patterns for AI agents and MCP servers. Each project reproduces one failure,
such as an endless tool loop or a session lost behind a load balancer, then measures it and tests a fix.

| Project | Problem | Approach | Result |
| --- | --- | --- | --- |
| [01 Runaway agent guard](01-runaway-agent-guard) | A stuck agent repeats itself until LangGraph's step limit | Stops on repeated results and on token, cost, time and call budgets, with a partial answer | 6 model calls instead of 5,003 |
| [02 Record and replay testing](02-record-replay-testing) | Tests with canned replies still pass after the agent has changed | Replays a recorded run and compares every request | 6 of 6 edits detected; canned replies detect 1 |
| [03 Checkpoint growth](03-checkpoint-growth) | LangGraph checkpoints grow much faster than the conversation | Prunes the SQLite database and checks that threads still resume | 30.83 MB reduced to 0.17 MB |
| [04 Context compaction](04-context-compaction) | Facts disappear when a long conversation is shortened | Compares cutting, summaries and pinned facts in a simulation | Pins with an appended summary keep 94% of the facts; cutting keeps none |
| [05 Multi-agent handoff](05-multi-agent-handoff) | Work is lost, repeated or passed in circles between agents | Validates each handoff, delivers it once and detects loops | 1 refund instead of 2 for a repeated message |
| [06 MCP session routing](06-mcp-session-routing) | "Session not found" when a server runs as more than one process | Compares round robin, sticky, stateless and explicit IDs on two server processes | With one worker stopped, explicit IDs keep 10 of 10 baskets and sticky routing keeps 5 |
| [07 MCP server testkit](07-mcp-server-testkit) | Server faults show up only as odd agent behaviour | Checks a local stdio server for faults in output, schemas, errors, speed, size and shutdown | 13 of 13 planted faults found |

## Run it

The only requirement is [uv](https://docs.astral.sh/uv/). Each demo takes less than a minute.

```
uv sync
uv run python 01-runaway-agent-guard/demo.py
uv run pytest 01-runaway-agent-guard
```

Replace the folder name to run another project. `uv run pytest` runs all the tests.

## Layout

Each project folder has a README with the results, limits and sources, the code, a `demo.py` and the tests.
`pyproject.toml` and `uv.lock` are shared. CI has one job per project, which runs the linter, the tests and
the demo.

## Scope and limits

- The models are scripted, so the results repeat and no API key is needed. Project 02 replays one
  recorded run of a small local model.
- All services, orders and facts are invented. Project 04 is a simulation with chosen loss rates.
- In project 07 the faults and the checks have the same author. The result shows that the checks work, not
  how many faults they find in other servers.
- The published numbers were measured on Windows 11 with Python 3.11 and the versions in `uv.lock`. CI
  runs on Ubuntu.
- The tests of each project fail when its fix is removed.
- The code is meant to be read and adapted. It is not packaged for installation.
