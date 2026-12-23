# 02: Record and replay testing

An agent test that calls a real model is slow and can fail by chance. A test with canned replies is fast,
but it usually hands back the next reply whatever the agent asked, so it still passes when the agent
is broken.

This records one real run, with every model reply and tool result, and replays it as a test that also
checks the questions.

## Run it

```
uv run python 02-record-replay-testing/demo.py
uv run pytest 02-record-replay-testing
```

Neither needs a model. `tapes/checkout.json` is one real run of Ministral 3 3B in LM Studio: three model
calls and two tool calls. The services and deploys in it are invented. To record your own:

```
uv run python 02-record-replay-testing/record.py --model MODEL_NAME
```

## What happens

```
Unchanged agent: replay passes in 1.5 ms (recording took 10,361 ms)

edit to the agent                   order-only test   matching replay
system prompt loses a sentence      passes            FAILS at step 1
tool description shortened          passes            FAILS at step 1
a tool is removed                   passes            FAILS at step 1
tool results cut to 40 characters   passes            FAILS at step 3
service names get a -prod suffix    passes            FAILS at step 2
step limit lowered to 2             FAILS             FAILS at step 5
```

The order-only test returns recorded replies in order and compares the final answer. It noticed one
edit out of six. The failure message shows where the run changed:

```
step 3, model request, messages[3].content
  recorded: ...t", "error_rate": "18%", "since": "14:02", "error": "pool ti
  now:      ...t", "error_rate": "1
```

## How it works

- **One method.** The agent makes every outside call through `tape.call(kind, request, do)`. The recorder
  runs `do()` and saves it. The player never runs it, so a replay cannot touch a real tool.
- **Requests must match** in kind, order and content. The first path that differs is reported.
- **The end is checked too.** If the agent stops early, the calls it did not make are an error.
- **Changing and secret values are replaced** before saving and before comparing: times, UUIDs and
  strings that look like keys. A clock in the prompt does not break the test.

## Limits

- It tests your code, not the model. After you change a prompt on purpose, record again and read the
  new answer. The replay cannot tell you if the new prompt is better.
- It is strict by design, so harmless wording changes fail as well.
- The key pattern covers strings that start with `sk-` or `FAKE-`. Add your own to `SCRUB`, and read a
  recording before you commit it.
- Parallel tool calls would need matching by content instead of order.
- I chose the six edits. They show the difference between the two tests, not a detection rate.

## Sources and other tools

- [VCR.py](https://vcrpy.readthedocs.io/en/latest/advanced.html) records HTTP. It does not match on the
  request body by default, and for a chat API the body is where the prompt is. Add `body` to `match_on`.
- [LangChain docs](https://docs.langchain.com/oss/python/langchain/test/integration-testing) describe
  recording HTTP calls for integration tests.
- [langchain-replay](https://github.com/sixty-north/langchain-replay) replays the model but runs your real tools.
- [Docker's cagent](https://www.docker.com/blog/deterministic-ai-testing-with-session-recording-in-cagent/)
  records whole agent sessions.
