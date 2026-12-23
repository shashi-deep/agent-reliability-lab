# Multi-agent handoff

Checks the message that one agent passes to another, delivers it once, and stops agents that pass a case
back and forth. Without such a contract, fields get lost, history is repeated, and a message that arrives
twice is processed twice. Often none of this raises an error.

## Run it

```
uv run python 05-multi-agent-handoff/demo.py
uv run pytest 05-multi-agent-handoff
```

The shop, the orders and the agents are invented, and the agents are scripted.

## Results

```
1. A field is lost (LangGraph subgraph, one side says order_id, the other orderId)
   plain:    billing received ['done'], no error
             parent ended with ['done', 'order_id'], so refund_id is gone too
   contract: needs a human: loop: billing already had this task with the same facts. Earlier: billing cannot start: order_id: Field required. Facts sent: ['amount_cents', 'message', 'orderId']
             refunds made: 0
             if triage corrects itself: Refunded 19.99, 4 handoffs

2. History is duplicated (both graphs append to `done`)
   plain:    ['triage: read message', 'triage: read message', 'billing: refunded']
   contract: ['read message', 'refund 1 for A-7']

3. The queue delivers the billing handoff twice
   plain:    2 refunds
   contract: 1 refund

4. Two agents keep handing the case to each other
   plain:    1000 turns at recursion_limit=1000, then an exception
   contract: 2 turns. needs a human: loop: triage already had this task with the same facts.
```

In cases 1, 2 and 4 the plain version is an ordinary LangGraph graph. In case 3 it is a worker loop that
trusts its queue.

## How it works

- An agent returns only what is new. The `Desk` builds the next message from the old one plus the reply, so
  no agent can drop earlier facts or repeat earlier history.
- The receiver states what it needs as a Pydantic model. A bad handoff goes back to its sender with the
  reason, before the receiver runs.
- Each handoff has a key made from the task, the receiver, the facts and the path so far. A second delivery
  returns the saved reply. The goal text is left out of the key, because a model may word it differently
  on a retry.
- The same agent with the same facts is a loop. Going back with a new fact is allowed, up to 8 handoffs.
- If a receiver started and never finished, the result is unknown. The desk does not retry it and asks for
  a human.

## Why LangGraph behaves this way

A subgraph and its parent share only the keys that both define. A key with another name is dropped in
both directions. If both use `operator.add` on the same list, the subgraph receives the list and returns
all of it, and the parent adds it to the copy it already has.

`add_messages` avoids the second problem for messages, because it merges them by ID.

## Limits

- The key stops a second delivery of the same handoff. If an agent does its work twice inside one run,
  that needs an idempotency key at the payment API.
- Validation checks shape and range. A wrong order number in the right format passes.
- The desk is one process with SQLite. Several machines would need a shared database with the same
  unique key.
- Two agents that change one fact each time pass the loop check until they reach the handoff limit.

## Sources

- [LangGraph docs on subgraphs](https://docs.langchain.com/oss/python/langgraph/use-subgraphs) and
  [on reducers](https://docs.langchain.com/oss/python/langgraph/graph-api).
- Tested with LangGraph 1.3.6 and Pydantic 2.14.
