# Context compaction

Compares ways to shorten a long conversation by how many of the user's facts survive. When a conversation
no longer fits the context window, something has to be removed, and it is often a rule or a number that the
user gave earlier. The agent raises no error. It continues without that fact.

This is a simulation. The conversations are generated, and the summariser is scripted.

## Run it

```
uv run python 04-context-compaction/demo.py
uv run pytest 04-context-compaction
```

## Results

```
20 chats of about 9,044 tokens, window 2,000 tokens
12 facts in each, 2 of them corrected later

strategy                     facts kept  old value left  valid history
cut oldest, anywhere                 0%         0 of 40        0 of 20
cut oldest, whole turns              0%         0 of 40       20 of 20
rewrite summary, keeps 95%          66%        30 of 40       20 of 20
rewrite summary, keeps 80%          28%        14 of 40       20 of 20
append summary, keeps 80%           82%        32 of 40       20 of 20
pin facts by rule                   67%         0 of 40       20 of 20
pin + append summary, 80%           94%        32 of 40       20 of 20

Each chat was summarised 7 to 9 times.
Facts the pin rules never caught:
  We settled on 30 days of log retention.
  Rollback here means make rollback ENV=stage.
  Reach me on pager extension 417.
  Whatever you do, leave the Frankfurt nodes alone.
```

- Cutting loses every fact. This follows from the setup: the facts are in the first half of the
  conversation, and the corrections come before the last quarter.
- Rewriting a summary loses a little on each pass. A summariser that keeps 95% per pass still kept only 66%
  after 7 to 9 passes. An appended summary processes each fact once, and kept 82% with a weaker summariser.
- Pins do not fade, but they hold only what a rule matched. The rules missed 4 of the 12 facts every time.
- After a correction such as "Actually, the replica port is 5434", a summary usually holds both values, and
  the model has to choose. Pins replace the old value, unless a summary next to them still contains it.
- Cutting at any message breaks the history. It can leave a tool result without its tool call, which chat
  APIs reject.

## How it works

`compact(messages, budget)` runs whenever the next model call would not fit.

- Cuts are made only before a user message, so a tool call and its result stay together. The current turn
  is never removed.
- The scripted summariser keeps each user statement with a fixed probability per pass. This shows the
  effect of repeated passes without a model.
- Pins live in the system message. A pin is stored under the words before "is", so a later sentence with
  the same subject replaces it.

## Limits

- "Kept" means that the text is still in the context. It does not mean that a model would use it.
- The 95% and 80% are chosen inputs, not measurements of a model.
- The facts and the pin rules were designed together, so the 67% applies to this set only.
- The subject rule is simple. "The staging cluster is down" would replace "The staging cluster is called
  quokka". In a deployed agent, let the model save a fact through a tool with a clear key.
- An appended summary and the list of pins both keep growing. A very long conversation needs a limit on them.
- If the current turn alone is larger than the window, the result is still too long.
- Token counts are an estimate, four characters per token.

## Sources

- [LangChain's `SummarizationMiddleware`](https://docs.langchain.com/oss/python/langchain/middleware/built-in)
  is a ready-made version for `create_agent`. By default it keeps the last 20 messages.
- [LangChain: INVALID_TOOL_RESULTS](https://python.langchain.com/docs/troubleshooting/errors/INVALID_TOOL_RESULTS)
  shows the error for a tool result without its call.
