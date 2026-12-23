"""A server on the official SDK. With NOISY=1 its tool also prints to stdout, a common mistake."""

import os
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field

server = MCPServer("notes", log_level="ERROR")
NOTES = {1: "Renew the example certificate.", 2: "Order more labels."}


@server.tool(annotations=ToolAnnotations(readOnlyHint=True))
def read_note(note_id: Annotated[int, Field(description="Number of the note, from 1.")]) -> str:
    """Return the text of one note."""
    if os.environ.get("NOISY"):
        print("debug: reading note", note_id, flush=True)
    if note_id not in NOTES:
        raise ToolError(f"No note {note_id}. Existing notes: {sorted(NOTES)}.")
    return NOTES[note_id]


server.run("stdio")
