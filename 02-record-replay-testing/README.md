# Record and replay testing

Records one agent run with a model, then replays it as a fast test that also checks what the agent asked.
A test that calls a model is slow and can fail by chance. A test with canned replies is fast, but it
usually returns the next reply whatever the request was, so it still passes when the agent is broken.

## Run it

```
uv run python 02-record-replay-testing/demo.py
uv run pytest 02-record-replay-testing
```

Neither command needs a model. `tapes/checkout.json` is one recorded run of Ministral 3 3B in LM Studio,
with three model calls and two tool calls. The services and deploys in it are invented. To make a new
recording:

```
uv run python 02-record-replay-testing/record.py --model MODEL_NAME
```

## Results

```
Unchanged agent: replay passes in 1.4 ms (recording took 10,361 ms)
Answer: The likely cause is a **database connection pool timeout** due to the recent deployment of version **v42**, which reduced the pool size from 50 to 5. Roll back to **v41**.

edit to the agent                   order-only test   matching replay
system prompt loses a sentence      passes            FAILS at step 1
tool description shortened          passes            FAILS at step 1
a tool is removed                   passes            FAILS at step 1
tool results cut to 40 characters   passes            FAILS at step 3
service names get a -prod suffix    passes            FAILS at step 2
step limit lowered to 2             FAILS             FAILS at step 5

tool results cut to 40 characters:
step 3, model request, messages[3].content
  recorded: ...t", "error_rate": "18%", "since": "14:02", "error": "pool ti
  now:      ...t", "error_rate": "1

step limit lowered to 2:
step 5: the run ended early, 1 recorded call(s) not made, next was a model call
```

The order-only test returns the recorded replies in order and compares the final answer. It detected one
of the six edits. The failure message of the matching replay shows where the run changed.

## How it works

- The agent makes every outside call through `tape.call(kind, request, do)`. The recorder runs `do()` and
  saves the result. The player never runs it, so a replay cannot touch a live tool.
- Requests must match in kind, order and content. The first path that differs is reported.
- If the agent stops early, the recorded calls it did not make are an error.
- Times, UUIDs and strings that look like keys are replaced before saving and before comparing. A clock in
  the prompt does not break the test, and keys do not end up in the recording.

## Limits

- The test covers the agent's code. After an intended change to a prompt, a new recording is needed, and
  someone has to read the new answer. A replay cannot tell whether the new prompt is better.
- Matching is strict, so harmless changes in wording fail as well.
- The key pattern covers strings that start with `sk-` or `FAKE-`. Other formats must be added to `SCRUB`,
  and a recording should be read before it is committed.
- Parallel tool calls would need matching by content instead of order.
- The six edits were chosen to show the difference between the two tests. They do not measure a general
  detection rate.

## Sources and other tools

- [VCR.py](https://vcrpy.readthedocs.io/en/latest/advanced.html) records HTTP. It does not match on the
  request body by default, and for a chat API the body holds the prompt. Add `body` to `match_on`.
- [LangChain docs](https://docs.langchain.com/oss/python/langchain/test/integration-testing) describe
  recording HTTP calls for integration tests.
- [langchain-replay](https://github.com/sixty-north/langchain-replay) replays the model but runs the live tools.
- [Docker's cagent](https://www.docker.com/blog/deterministic-ai-testing-with-session-recording-in-cagent/)
  records whole agent sessions.
