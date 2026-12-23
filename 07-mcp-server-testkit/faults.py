"""Every fault that servers/faulty_server.py can show, and the check that should catch it."""

EXPECTED = {
    "prints-to-stdout": "stdout",
    "no-description": "schema",
    "required-not-defined": "schema",
    "schema-not-an-object": "schema",
    "vague-error": "errors",
    "stack-trace": "errors",
    "error-as-success": "errors",
    "unknown-tool-accepted": "errors",
    "slow-tool": "speed",
    "hanging-tool": "speed",
    "blocking-tool": "speed",
    "huge-result": "size",
    "ignores-stdin-close": "shutdown",
}
