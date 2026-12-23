"""An MCP server in plain JSON-RPC, without an SDK, that can be given one fault at a time.

python faulty_server.py [FAULT]     the names are in ../faults.py; with none, it is healthy
"""

import json
import sys
import threading
import time

FAULT = sys.argv[1] if len(sys.argv) > 1 else ""
ORDERS = {"A-1": "2 lamps", "A-2": "1 desk"}


def tool() -> dict:
    order = {"type": "string", "description": "Order number, such as A-1.", "examples": ["A-1"]}
    schema = {"type": "object", "properties": {"order": order}, "required": ["order"]}
    if FAULT == "required-not-defined":
        schema["required"] = ["order", "customer"]
    if FAULT == "schema-not-an-object":
        schema = {"order": "string"}
    listed = {
        "name": "read_order",
        "description": "Return the items of one order.",
        "inputSchema": schema,
        "annotations": {"readOnlyHint": True},
    }
    if FAULT == "no-description":
        del listed["description"]
    return listed


def say(text: str, error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": text}], "isError": error}


def call(name: str, arguments: dict) -> dict:
    if name != "read_order":
        if FAULT == "unknown-tool-accepted":
            return say("done")
        raise LookupError(f"Unknown tool: {name}")
    if FAULT == "prints-to-stdout":
        print("DEBUG looking up order", flush=True)
    if FAULT == "slow-tool" and arguments:
        time.sleep(1)
    if FAULT in ("hanging-tool", "blocking-tool") and arguments:
        time.sleep(60)
    if FAULT == "huge-result" and arguments:
        return say("order line, " * 10_000)
    if "order" not in arguments:
        if FAULT == "vague-error":
            return say("Something went wrong", error=True)
        if FAULT == "stack-trace":
            trace = 'Traceback (most recent call last):\n  File "app.py", line 1\nKeyError: order'
            return say(trace, error=True)
        problem = "Missing argument 'order', such as A-1."
        return say(problem, error=FAULT != "error-as-success")
    return say(ORDERS.get(arguments["order"], "no such order"))


def answer(message: dict) -> None:
    method, params = message["method"], message.get("params") or {}
    reply = {"jsonrpc": "2.0", "id": message["id"]}
    try:
        if method == "initialize":
            info = {"name": "orders", "version": "1.0.0"}
            reply["result"] = {
                "protocolVersion": "2025-11-25",
                "serverInfo": info,
                "capabilities": {"tools": {}},
            }
        elif method == "tools/list":
            reply["result"] = {"tools": [tool()]}
        elif method == "tools/call":
            reply["result"] = call(params["name"], params.get("arguments") or {})
        else:
            reply["error"] = {"code": -32601, "message": f"Method not found: {method}"}
    except LookupError as error:
        reply["error"] = {"code": -32602, "message": str(error)}
    print(json.dumps(reply), flush=True)


for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request:
        continue
    if FAULT == "blocking-tool":
        answer(request)
    else:
        threading.Thread(target=answer, args=(request,), daemon=True).start()
if FAULT == "ignores-stdin-close":
    time.sleep(60)
