# MCP server testkit

Starts a local MCP server, checks it for faults that confuse agents, and prints a report. Such faults
rarely show up as server errors. A stray `print` breaks the connection, a tool hangs, or an error says only
"Something went wrong" and the model cannot correct its call.

The exit code is 1 if a check fails, so it can run in CI.

## Run it

```
uv run python 07-mcp-server-testkit/demo.py
uv run pytest 07-mcp-server-testkit
```

To check another server, put its command after `--`:

```
uv run python 07-mcp-server-testkit/testkit.py --args search='{"query": "test"}' -- python my_server.py
```

It calls only tools that are marked read-only, plus those named with `--args`.

## Results

The report for a server with a vague error message:

```
tools listed: 1, called: read_order
ok   stdout
ok   schema
FAIL errors
       read_order without arguments: the message does not name order: 'Something went wrong'
ok   speed
ok   size
ok   shutdown
```

The demo runs the same server with 13 faults, one at a time. Each one was found:

| Check | Faults found |
| --- | --- |
| stdout | debug output on stdout |
| schema | no description, a required parameter that is not defined, a schema that is not an object |
| errors | vague message, stack trace, error reported as success, unknown tool accepted |
| speed | slow tool, hanging tool, hanging tool that blocks the whole server |
| size | a result of 120,030 characters |
| shutdown | still running after stdin was closed |

Two healthy servers passed every check, one on the official Python SDK and one without an SDK.

With SDK 2.4.1, `print()` inside a tool does not break the server. The SDK keeps the original stdout for
itself and sends prints to stderr. A server without the SDK has no such protection.

## How it works

- The testkit speaks raw JSON-RPC over stdio, because a client library may hide a bad line or a late answer.
- It asks for the 2026-07-28 protocol first and falls back to the older handshake, as the specification
  suggests.
- Arguments come from the schema: defaults, examples, enums, or a simple value of the right type.
- After a tool hangs, it asks for the tool list. If that fails too, one bad call blocks every client.
- An error passes if it is marked as an error and names the missing parameter or the unknown tool.

## Limits

- The faults and the checks have the same author. 13 of 13 shows that the checks work, not that they find
  every problem.
- `readOnlyHint` is a claim by the server. Do not run the testkit on a server you do not trust.
- It covers stdio and tools. Resources, prompts and output schemas are not checked.
- The thresholds are chosen defaults. No answer for 10 s counts as hanging, over 3 s as slow, and over
  40,000 characters as too big. The demo uses shorter times.
- The specification lists an unknown tool as a protocol error. SDK 2.4.1 returns it as a tool error. The
  testkit accepts both.

## Sources and other tools

- MCP specification: [stdio](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio) for
  stdout and shutdown, [tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) for
  schemas, names and errors.
- [MCP conformance tests](https://github.com/modelcontextprotocol/conformance) check HTTP servers against
  the specification. Use them for protocol details that are not covered here.
- [MCP Inspector](https://github.com/modelcontextprotocol/inspector) is the official tool for trying a server
  interactively, and it has a CLI for scripts.
- [mcp-probe](https://github.com/markndg/mcpcheck) runs user-written test suites against a stdio server.
