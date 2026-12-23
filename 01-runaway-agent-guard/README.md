# 01: Runaway agent guard

An agent that gets stuck asks for the same thing again and again. Every step sends the whole history,
so the bill grows with the square of the number of steps, and at the end there is no answer.

LangGraph has a step limit, but the default is no longer a safety net. It was 25 up to 1.0.5, 10,000
from 1.0.6, and has been 10,007 since 1.1.4.

## Run it

```
uv run python 01-runaway-agent-guard/demo.py
uv run pytest 01-runaway-agent-guard
```

The models are scripted, so the results repeat and no API key is needed.

## What happens

```
No guard, an agent that repeats one call (example price: $1 in / $4 out per 1M tokens)
recursion_limit    model calls         tokens        cost   ended with
25 (old default)            12          2,421     $0.0029   GraphRecursionError, no answer
default today            5,003    375,104,854   $375.2850   GraphRecursionError, no answer

agent                    model calls   tokens  seconds   ended with
same call for ever                 6      678      0.0   no new information in the last 3 tool results
two calls in a cycle               5      510      0.0   no new information in the last 3 tool results
rephrases the question             6      678      0.0   no new information in the last 3 tool results
always a new result               14   16,184      0.0   the next call could pass the cost limit ($0.02)
tool that hangs 30 s               2       89      2.0   time limit reached (2 s)
healthy, polls a job               6      444      0.0   a normal answer
```

The second table is with the guard. Instead of an exception, the user gets what was found:

```
Incomplete answer. Stopped early: no new information in the last 3 tool results.
Found so far:
- alpha small plan: 4 dollars per month  [search({"query": "alpha small plan price"})]
- beta small plan: 5 dollars per month  [search({"query": "beta small plan price"})]
Tried without success:
- search({"query": "gamma small plan price"}), 4 time(s)
```

## How it works

- **It looks at results, not arguments.** Three tool results in a row that were already seen means the
  agent is not learning anything. One rule covers a repeated call, a cycle, and a model that rewords
  the question. Polling is fine as long as the answer changes.
- **Budgets are checked before the call that would break them.** The next prompt is at least the last
  prompt, the last reply and the new tool results, so its size is known in advance.
- **Nothing is counted in memory.** `why_stop` reads the message history. A run that crashes and
  resumes from a checkpoint keeps the budget it has already spent.
- **Tools get the time that is left.** A hanging tool cannot hold the run past the time limit.

## Limits

- Token counts are an estimate, four characters per token. With a real model, the same code reads the
  `usage_metadata` of each reply. The prices are round example numbers.
- A tool that returns the same "pending" three times is stopped too. Raise `stale_results` for slow jobs.
- A result with a timestamp always looks new. Then only the budgets stop the run.
- A tool that times out keeps running in its thread. Python cannot kill a thread.
- A slow model call is not interrupted. Set a timeout on the model client.
- If you trim the history, the trimmed calls no longer count.

## Sources

- [LangGraph docs](https://docs.langchain.com/oss/python/langgraph/graph-api) for the recursion limit. I
  also read the default in the 1.0.5, 1.0.6, 1.1.3, 1.1.4 and 1.3.6 packages. The environment variable
  `LANGGRAPH_DEFAULT_RECURSION_LIMIT` changes it.
- LangChain has [`ModelCallLimitMiddleware` and `ToolCallLimitMiddleware`](https://docs.langchain.com/oss/python/langchain/middleware/built-in)
  for `create_agent`. They limit the number of calls. This adds tokens, cost, time and "nothing new".
- Tested with LangGraph 1.3.6.
