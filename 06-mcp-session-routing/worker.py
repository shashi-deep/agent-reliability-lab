"""One MCP server process with two ways to keep a shopping basket.

python worker.py PORT NAME DATABASE [--stateless]
"""

import argparse
import sqlite3
import uuid
from contextlib import closing
from typing import TypedDict

from mcp.server.mcpserver import Context, MCPServer

parser = argparse.ArgumentParser()
parser.add_argument("port", type=int)
parser.add_argument("name")
parser.add_argument("database")
parser.add_argument("--stateless", action="store_true")
args = parser.parse_args()

server = MCPServer("baskets", log_level="ERROR")
in_memory: dict[str, list[str]] = {}


class Added(TypedDict):
    worker: str
    items: int


@server.tool()
def add_item(item: str, ctx: Context) -> Added:
    """Add an item to the basket of this session. The basket lives in this process."""
    session = (ctx.headers or {}).get("mcp-session-id") or f"no session {uuid.uuid4()}"
    basket = in_memory.setdefault(session, [])
    basket.append(item)
    return {"worker": args.name, "items": len(basket)}


@server.tool()
def create_basket() -> str:
    """Return a new basket id. Pass it to add_to_basket."""
    return f"basket_{uuid.uuid4().hex}"


@server.tool()
def add_to_basket(basket_id: str, item: str) -> Added:
    """Add an item to a basket by id. The basket lives in a database that all workers share."""
    with closing(sqlite3.connect(args.database, timeout=10)) as shared, shared:
        shared.execute("CREATE TABLE IF NOT EXISTS items (basket TEXT, item TEXT)")
        shared.execute("INSERT INTO items VALUES (?, ?)", (basket_id, item))
        rows = shared.execute("SELECT item FROM items WHERE basket = ?", (basket_id,)).fetchall()
    return {"worker": args.name, "items": len(rows)}


server.run(
    "streamable-http",
    port=args.port,
    json_response=True,
    stateless_http=args.stateless,
)
