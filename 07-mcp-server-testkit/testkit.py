"""Check a local MCP server for faults that make agents fail, and print a report.

    python testkit.py [--timeout 10] [--args TOOL='{"id": 1}'] -- COMMAND [ARGS...]

It talks raw JSON-RPC over stdio, so it sees what a client library would hide. It only calls tools
that say they are read-only, or that you name with --args. Exits 1 if any check fails.
"""

from __future__ import annotations

import argparse
import json
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field

from jsonschema import Draft202012Validator, SchemaError

VERSION = "2026-07-28"
META = {
    "io.modelcontextprotocol/protocolVersion": VERSION,
    "io.modelcontextprotocol/clientCapabilities": {},
    "io.modelcontextprotocol/clientInfo": {"name": "testkit", "version": "0"},
}
CHECKS = ["stdout", "schema", "errors", "speed", "size", "shutdown"]
TRACEBACK = re.compile(r"Traceback \(most recent call last\)|\n\s+at .+:\d+")


@dataclass
class Limits:
    timeout: float = 10.0  # no answer after this long counts as hanging
    slow: float = 3.0
    result_chars: int = 40_000  # about 10,000 tokens
    exit_seconds: float = 5.0


@dataclass
class Report:
    findings: dict[str, list[str]] = field(default_factory=lambda: {c: [] for c in CHECKS})
    tools: int = 0
    called: list[str] = field(default_factory=list)

    @property
    def failed(self) -> list[str]:
        return [check for check, found in self.findings.items() if found]


class NoAnswer(Exception):
    """The server did not answer this method in time."""


class Refused(Exception):
    """The server answered a request it must support with an error."""


class Server:
    """A server process, with every line of its stdout kept."""

    def __init__(self, command: list[str]) -> None:
        pipe = subprocess.PIPE
        self.process = subprocess.Popen(command, stdin=pipe, stdout=pipe, stderr=subprocess.DEVNULL)
        self.answers: queue.Queue[dict] = queue.Queue()
        self.noise: list[str] = []
        self.meta: dict = {"_meta": META}
        self.next_id = 0
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self) -> None:
        for raw in self.process.stdout:
            line = raw.decode("utf-8", "replace").strip()
            try:
                message = json.loads(line)
            except ValueError:
                message = None
            if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                self.noise.append(line)
            elif "id" in message and "method" not in message:  # not a request by the server
                self.answers.put(message)

    def send(self, message: dict) -> None:
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
        self.process.stdin.flush()

    def ask(self, method: str, params: dict | None = None, timeout: float = 10.0) -> dict:
        """Return the whole answer: a dict with either `result` or `error`."""
        self.next_id += 1
        ends = time.monotonic() + timeout
        try:
            message = {"id": self.next_id, "method": method}
            self.send({**message, "params": {**(params or {}), **self.meta}})
            while True:
                answer = self.answers.get(timeout=max(ends - time.monotonic(), 0.001))
                if answer["id"] == self.next_id:  # skip late answers to earlier requests
                    return answer
        except (queue.Empty, OSError):
            raise NoAnswer(method) from None

    def connect(self, timeout: float) -> None:
        """Probe for the 2026-07-28 protocol, then fall back to the older handshake."""
        try:
            if "result" in self.ask("server/discover", timeout=timeout):
                return
        except NoAnswer:
            pass
        self.meta = {}
        client = {"protocolVersion": "2025-11-25", "capabilities": {}}
        client["clientInfo"] = {"name": "testkit", "version": "0"}
        self.ask("initialize", client, timeout)
        self.send({"method": "notifications/initialized"})

    def tools(self, timeout: float) -> list[dict]:
        found, cursor = [], None
        while True:
            answer = self.ask("tools/list", {"cursor": cursor} if cursor else {}, timeout)
            if "error" in answer:
                raise Refused(f"tools/list failed: {text_of(answer)!r}")
            page = answer.get("result", {})
            found += page.get("tools", [])
            cursor = page.get("nextCursor")
            if not cursor:
                return found


# --- the checks ---------------------------------------------------------------------------


def check_schema(tool: dict) -> list[str]:
    name, schema = tool.get("name", "?"), tool.get("inputSchema")
    problems = []
    if not tool.get("description"):
        problems.append(f"{name}: no description, so a model has to guess what it does")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name):
        problems.append(f"{name}: name has characters that clients may reject")
    if not isinstance(schema, dict) or schema.get("type") != "object":
        return [*problems, f'{name}: inputSchema is not an object schema ("type": "object")']
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as error:
        return [*problems, f"{name}: inputSchema is not valid JSON Schema: {error.message}"]
    known = schema.get("properties", {})
    for missing in sorted(set(schema.get("required", [])) - set(known)):
        problems.append(f"{name}: '{missing}' is required but not defined")
    for key, value in known.items():
        if isinstance(value, dict) and not value.get("description"):
            problems.append(f"{name}: parameter '{key}' has no description")
    return problems


def text_of(answer: dict) -> str:
    if "error" in answer:
        return str(answer["error"].get("message", ""))
    content = answer.get("result", {}).get("content", [])
    return "\n".join(str(part.get("text", "")) for part in content)


def is_error(answer: dict) -> bool:
    return "error" in answer or answer.get("result", {}).get("isError") is True


def check_error(label: str, answer: dict, must_mention: list[str]) -> list[str]:
    """An error must be marked as one, and say enough for a model to correct itself."""
    text = text_of(answer)
    if not is_error(answer):
        return [f"{label}: reported as a success"]
    problems = []
    if TRACEBACK.search(text):
        problems.append(f"{label}: the message contains a stack trace")
    if not any(word in text for word in must_mention):
        problems.append(f"{label}: the message does not name {' or '.join(must_mention)}: {text!r}")
    return problems


def example(schema: dict | bool):
    """A plausible value for a parameter."""
    if not isinstance(schema, dict):  # `true` is a schema that allows anything
        return "example"
    for key in ("default", "const"):
        if key in schema:
            return schema[key]
    for key in ("examples", "enum"):
        if schema.get(key):
            return schema[key][0]
    for key in ("anyOf", "oneOf"):  # how a union or an optional value is written
        if schema.get(key) and "type" not in schema:
            return example(schema[key][0])
    kinds = {"integer": schema.get("minimum", 1), "number": schema.get("minimum", 1.0)}
    kinds |= {"boolean": True, "array": [], "object": {}, "null": None}
    kind = schema.get("type")
    return kinds.get(kind[0] if isinstance(kind, list) else kind, "example")


def run_checks(command: list[str], limits: Limits, given: dict[str, dict]) -> Report:
    report = Report()
    found = report.findings
    server = Server(command)
    try:
        server.connect(limits.timeout)
        tools = server.tools(limits.timeout)
        report.tools = len(tools)
        names = [tool.get("name", "?") for tool in tools]
        for name in sorted({n for n in names if names.count(n) > 1}):
            found["schema"].append(f"{name}: two tools have this name")
        for tool in tools:
            found["schema"] += check_schema(tool)

        made_up = {"name": "no_such_tool", "arguments": {}}
        unknown = server.ask("tools/call", made_up, limits.timeout)
        found["errors"] += check_error("unknown tool", unknown, ["no_such_tool"])

        for tool in tools:
            name = tool.get("name", "?")
            read_only = (tool.get("annotations") or {}).get("readOnlyHint") is True
            if read_only or name in given:
                report.called.append(name)
                call_tool(server, tool, given.get(name), limits, found)
    except NoAnswer as error:
        found["speed"].append(f"no answer to {error} within {limits.timeout:g} s")
    except Refused as error:
        found["errors"].append(str(error))
    finally:
        try:
            server.process.stdin.close()
            server.process.wait(limits.exit_seconds)
        except (subprocess.TimeoutExpired, OSError):
            seconds = f"{limits.exit_seconds:g} s"
            found["shutdown"].append(f"still running {seconds} after stdin was closed")
            server.process.kill()
            server.process.wait()
        server.reader.join(2)
    if server.noise:
        found["stdout"].append(
            f"{len(server.noise)} line(s) on stdout are not JSON-RPC, first: {server.noise[0]!r}"
        )
    return report


def call_tool(server: Server, tool: dict, given: dict | None, limits: Limits, found: dict) -> None:
    name = tool["name"]
    schema = tool.get("inputSchema") or {}
    required = schema.get("required", [])
    known = schema.get("properties", {})

    def call(arguments: dict) -> dict:
        return server.ask("tools/call", {"name": name, "arguments": arguments}, limits.timeout)

    arguments = given if given is not None else {k: example(known.get(k, {})) for k in required}
    began = time.monotonic()
    try:
        answer = call(arguments)
        took = time.monotonic() - began
        without = call({}) if required else None
    except NoAnswer:
        found["speed"].append(f"{name}: no answer within {limits.timeout:g} s")
        try:
            server.ask("tools/list", timeout=limits.timeout)
        except NoAnswer:
            found["speed"].append(f"{name}: blocks the whole server while it hangs")
        return
    if took > limits.slow:
        found["speed"].append(f"{name}: took {took:.1f} s (limit {limits.slow:g} s)")
    size = len(json.dumps(answer.get("result", {}).get("content", "")))
    if size > limits.result_chars:
        found["size"].append(
            f"{name}: result has {size:,} characters (limit {limits.result_chars:,})"
        )
    if without:
        found["errors"] += check_error(f"{name} without arguments", without, required)


# --- the report ---------------------------------------------------------------------------


def show(report: Report) -> None:
    print(f"tools listed: {report.tools}, called: {', '.join(report.called) or 'none'}")
    for check, problems in report.findings.items():
        print(f"{'FAIL' if problems else 'ok':<5}{check}")
        for problem in problems:
            print(f"       {problem}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=Limits.timeout)
    parser.add_argument("--args", action="append", default=[], metavar="TOOL=JSON")
    split = sys.argv.index("--") if "--" in sys.argv else len(sys.argv)
    args, command = parser.parse_args(sys.argv[1:split]), sys.argv[split + 1 :]
    if not command:
        parser.error("put the server command after --")
    program = shutil.which(command[0])  # also finds npx.cmd and .exe files on Windows
    if program is None:
        parser.error(f"cannot find the command {command[0]!r}")
    given = {name: json.loads(value) for name, _, value in (a.partition("=") for a in args.args)}
    report = run_checks([program, *command[1:]], Limits(timeout=args.timeout), given)
    show(report)
    return bool(report.failed)


if __name__ == "__main__":
    sys.exit(main())
