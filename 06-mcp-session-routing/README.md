# 06: MCP session routing

An MCP server works with one process. Then it gets a second one behind a load balancer, and clients start
to see "Session not found". In the older protocol versions a session lives in the memory of one
process, and the next request may go to the other one.

This runs two real server processes behind a small proxy and compares the ways to fix it.

## Run it

```
uv run python 06-mcp-session-routing/demo.py
uv run pytest 06-mcp-session-routing
```

Everything runs on localhost, with the official Python SDK as client and server.

## What happens

Ten clients at once each put four items in a basket. A basket is right if the last answer says four.

```
Both workers stay up
setup                           calls ok  baskets right  sessions   by worker
sessions, round robin              14/40           2/10        10   A=8 B=6
    26 x SessionNotFoundError: Session not found
sessions, sticky                   40/40          10/10        10   A=20 B=20
stateless_http, round robin        40/40           0/10         0   A=20 B=20
2026-07-28 + basket id             40/40          10/10         0   A=20 B=20

Worker B stops halfway
setup                           calls ok  baskets right  sessions   by worker
sessions, sticky                   30/40           5/10        10   A=20 B=10
    10 x MCPError: Server returned an error response
stateless_http, round robin        40/40           0/10         0   A=30 B=10
2026-07-28 + basket id             40/40          10/10         0   A=30 B=10
```

The first row depends on timing. Over six runs it was between 14 and 26 of 40 calls. The other rows had
the same counts every time.

- **Sticky routing works until a worker goes away.** Then its sessions go with it, which also happens on
  every deploy.
- **`stateless_http=True` answers every call, but forgets.** Every basket was wrong and no call failed. It
  is only a fix for tools that keep nothing between calls.
- **An explicit basket ID in a shared store works on any worker**, with nothing to configure in the proxy.

## What the 2026-07-28 spec changed

- Sessions and the `Mcp-Session-Id` header are gone, and so is the `initialize` handshake. Each request
  carries its own version and capabilities.
- State across calls uses a handle that the server creates and the client sends as a normal argument.
  The spec's own example is a `create_basket` tool.
- The Python SDK serves both. A 2026-07-28 request is always handled without a session. `stateless_http`
  only affects older clients, so they still need one of the fixes above.

## How it works

- `worker.py` has two tools for the same job: `add_item` keeps the basket in memory under the session ID, and
  `add_to_basket` keeps it in SQLite under an ID from `create_basket`.
- `proxy.py` is round robin. In sticky mode it remembers which worker created each session. It tries the
  other worker only if the connection was refused, because then nothing was sent.

## Limits

- An ID is not a permission. A real server must check on every call that the caller owns the basket.
- The proxy is a teaching tool. It has no health checks, and it keeps its session table in memory.
- SQLite is shared by two processes on one machine here. Real replicas need a network database.
- A client could start a new session after the error. It would work again, with an empty basket.

## Sources

- [MCP changelog for 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/changelog)
  (SEP-2567 and SEP-2575) and [stateful tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools).
- [Python SDK: deploy and scale](https://py.sdk.modelcontextprotocol.io/v2/run/deploy/).
- [python-sdk#880](https://github.com/modelcontextprotocol/python-sdk/issues/880): the same problem with
  several server tasks behind a load balancer, and the maintainers' answer.
- Tested with `mcp` 2.4.1.
