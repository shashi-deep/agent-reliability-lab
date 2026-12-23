# 07: MCP server testkit

Many faults in an MCP server show up only as an agent that behaves oddly: a stray `print` breaks the
connection, a tool hangs, an error says "Something went wrong" and the model cannot correct itself.

This starts a local server, looks for these faults, and prints a report. The exit code is 1 if a check
fails, so it can run in CI.

## Run it

```
uv run python 07-mcp-server-testkit/demo.py
uv run pytest 07-mcp-server-testkit
```

On your own server, with the command after `--`:

```
uv run python 07-mcp-server-testkit/testkit.py --args search='{"query": "test"}' -- python my_server.py
```

It calls only tools that say they are read-only, plus those you name with `--args`.

## What happens

One server with a vague error message:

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

| Check | Faults it found |
| --- | --- |
| stdout | debug output on stdout |
| schema | no description, a required parameter that is not defined, a schema that is not an object |
| errors | vague message, stack trace, error reported as success, unknown tool accepted |
| speed | slow tool, hanging tool, hanging tool that blocks the whole server |
| size | a result of 120,030 characters |
| shutdown | still running after stdin was closed |

Two healthy servers, one written by hand and one on the official Python SDK, passed every check.

One result I did not expect: `print()` inside a tool did not break the server on SDK 2.4.1. The SDK keeps
the real stdout for itself and sends prints to stderr. A hand-written server has no such protection.

## How it works

- It speaks raw JSON-RPC over stdio, because a client library may hide a bad line or a late answer.
- It asks for the 2026-07-28 protocol first and falls back to the older handshake, as the spec suggests.
- Arguments come from the schema: defaults, examples, enums, or a simple value of the right type.
- After a tool hangs, it asks for the tool list. If that fails too, one bad call stops everyone.
- An error passes if it is marked as an error and names the missing parameter or the unknown tool.

## Limits

- I wrote the faults as well as the checks. 13 of 13 shows that the checks work, not that they find
  every problem.
- `readOnlyHint` is a claim by the server. Do not point this at a server you do not trust.
- stdio only. Tools, not resources or prompts. Output schemas are not checked.
- The limits are my choice: 10 s without an answer is hanging, over 3 s is slow, over 40,000 characters
  is too big. The demo uses shorter times.
- The spec lists an unknown tool as a protocol error. SDK 2.4.1 returned it as a tool error. The testkit
  accepts both.

## Sources and other tools

- MCP spec: [stdio](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio) for
  stdout and shutdown, [tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) for
  schemas, names and errors.
- [MCP conformance tests](https://github.com/modelcontextprotocol/conformance) check HTTP servers against
  the spec. Use them for protocol details that this does not cover.
- [MCP Inspector](https://github.com/modelcontextprotocol/inspector) is the official tool for trying a server
  by hand, and it has a CLI for scripts.
- [mcp-probe](https://github.com/markndg/mcpcheck) runs test suites that you write against a stdio server.
