# MCP session routing

Compares ways to run an MCP server as several processes behind a load balancer without losing sessions. In
the older protocol versions a session lives in the memory of one process. The next request may go to another
process, and the client gets "Session not found".

The test setup is two server processes behind a proxy.

## Run it

```
uv run python 06-mcp-session-routing/demo.py
uv run pytest 06-mcp-session-routing
```

Everything runs on localhost, with the official Python SDK as client and server.

## Results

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

- Sticky routing works until a worker stops. Its sessions are then lost, which also happens on every deploy.
- `stateless_http=True` answers every call but keeps nothing. Every basket was wrong and no call failed. It
  suits only tools that keep no state between calls.
- An explicit basket ID in a shared store works on any worker and needs no configuration in the proxy.

## What the 2026-07-28 specification changed

- Sessions and the `Mcp-Session-Id` header are gone, and so is the `initialize` handshake. Each request
  carries its own version and capabilities.
- State across calls uses a handle that the server creates and the client sends as a normal argument.
  The example in the specification is a `create_basket` tool.
- The Python SDK serves both. A 2026-07-28 request is always handled without a session. `stateless_http`
  affects only older clients, so they still need one of the fixes above.

## How it works

- `worker.py` has two tools for the same job. `add_item` keeps the basket in memory under the session ID, and
  `add_to_basket` keeps it in SQLite under an ID from `create_basket`.
- `proxy.py` is round robin. In sticky mode it remembers which worker created each session. It tries the
  other worker only if the connection was refused, because then nothing was sent.

## Limits

- An ID is not a permission. A deployed server must check on every call that the caller owns the basket.
- The proxy exists for this comparison. It has no health checks, and it keeps its session table in memory.
- SQLite is shared by two processes on one machine here. Replicas on several machines need a network database.
- A client could start a new session after the error. It would work again, with an empty basket.

## Sources

- [MCP changelog for 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/changelog)
  (SEP-2567 and SEP-2575) and [stateful tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools).
- [Python SDK: deploy and scale](https://py.sdk.modelcontextprotocol.io/v2/run/deploy/).
- [python-sdk#880](https://github.com/modelcontextprotocol/python-sdk/issues/880): the same problem with
  several server tasks behind a load balancer, and the maintainers' answer.
- Tested with `mcp` 2.4.1.
