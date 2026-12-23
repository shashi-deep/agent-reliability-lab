# 05: Multi-agent handoff

When one agent passes work to another, the message between them is the weak spot. Fields get lost,
history gets repeated, the same message arrives twice, or two agents keep passing the case back and
forth. Often nothing raises an error.

This reproduces all four, then fixes them with one small contract for the handoff.

## Run it

```
uv run python 05-multi-agent-handoff/demo.py
uv run pytest 05-multi-agent-handoff
```

The shop, the orders and the agents are invented, and the agents are scripted.

## What happens

| Fault | Plain | With the contract |
| --- | --- | --- |
| One side says `order_id`, the other `orderId` | billing starts without the order, no error | refused before any work, 0 refunds |
| Both graphs append to `done` | the first entry appears twice | each entry once |
| The queue delivers the handoff twice | **2 refunds** | 1 refund |
| Two agents each think it is the other's job | 1000 turns, then an exception | stopped after 2 turns |

The first two "plain" results and the last are ordinary LangGraph graphs. The third is a worker loop that
trusts its queue. When the contract stops a task, it says why:

```
needs a human: loop: billing already had this task with the same facts. Earlier: billing cannot
start: order_id: Field required. Facts sent: ['amount_cents', 'message', 'orderId']
```

(The line is wrapped here.) If the first agent corrects itself after the refusal, the task goes through.

## How it works

- **An agent returns only what is new.** The `Desk` builds the next message from the old one plus the
  reply. No agent can forget earlier facts or repeat earlier history.
- **The receiver states what it needs** as a Pydantic model. A bad handoff goes back to its sender with
  the reason, before the receiver runs.
- **Each handoff has a key**, made from the task, the receiver, the facts and the path so far. A second
  delivery returns the saved reply. The goal text is not part of the key, because a model may word it
  differently on a retry.
- **A loop is the same agent with the same facts.** Going back with a new fact is allowed, up to 8 handoffs.
- **A crash is not a retry.** If a receiver started and never finished, the result is unknown, and a human
  has to look.

## Why LangGraph does this

A subgraph and its parent share only the keys that both define. A key with another name is dropped in
both directions. If both use `operator.add` on the same list, the subgraph receives the list and returns
all of it, and the parent adds it to the copy it already has.

`add_messages` avoids the second problem for messages, because it merges them by ID.

## Limits

- The key stops a second delivery of the same handoff. If an agent does its work twice inside one run,
  that needs an idempotency key at the payment API.
- Validation checks shape and range. A wrong order number in the right format passes.
- The desk is one process with SQLite. For several machines, use a shared database with the same
  unique key.
- Two agents that change one fact each time still pass the loop check, until the handoff limit.

## Sources

- [LangGraph docs on subgraphs](https://docs.langchain.com/oss/python/langgraph/use-subgraphs) and
  [on reducers](https://docs.langchain.com/oss/python/langgraph/graph-api).
- Tested with LangGraph 1.3.6 and Pydantic 2.14.
