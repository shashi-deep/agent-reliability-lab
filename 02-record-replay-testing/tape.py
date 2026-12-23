"""Record every model reply and tool result of an agent run, then replay it as a test.

Both classes have one method, `call(kind, request, do)`. The recorder runs `do()` and saves the
request with its response. The player never runs `do()`: it checks that the request is the same as
the recorded one and returns the saved response, or raises `Divergence`.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

# Replaced before saving and before comparing, so they never count as a difference.
SCRUB = {
    r"\b(?:sk|FAKE)-[A-Za-z0-9-]{4,}": "<secret>",
    r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?": "<time>",
    r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b": "<uuid>",
}


class Divergence(AssertionError):
    """The agent did something the recording did not."""


def scrub(value: Any) -> Any:
    if isinstance(value, str):
        for pattern, name in SCRUB.items():
            value = re.sub(pattern, name, value)
        return value
    if isinstance(value, dict):
        return {key: scrub(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [scrub(item) for item in value]
    return value


def first_difference(old: Any, new: Any, path: str = "") -> tuple[str, Any, Any] | None:
    """The path of the first value that differs, with both values."""
    if isinstance(old, dict) and isinstance(new, dict):
        for key in [*old, *(k for k in new if k not in old)]:
            where = f"{path}.{key}" if path else key
            if key not in old or key not in new:
                return where, old.get(key, "<missing>"), new.get(key, "<missing>")
            if found := first_difference(old[key], new[key], where):
                return found
        return None
    if isinstance(old, list) and isinstance(new, list):
        for i, (a, b) in enumerate(zip(old, new, strict=False)):
            if found := first_difference(a, b, f"{path}[{i}]"):
                return found
        if len(old) != len(new):
            return f"{path} length", len(old), len(new)
        return None
    return None if old == new else (path, old, new)


def excerpt(old: Any, new: Any, width: int = 60) -> tuple[str, str]:
    """Cut long strings down to the part around the first difference."""
    a, b = (v if isinstance(v, str) else json.dumps(v) for v in (old, new))
    if a == b:  # the same characters with another type, such as "1" and 1
        a, b = json.dumps(old), json.dumps(new)
    same = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), 0)
    same = same or min(len(a), len(b)) * (a.startswith(b) or b.startswith(a))
    start = max(same - 20, 0)
    cut = [f"{'...' * (start > 0)}{t[start : start + width]}" for t in (a, b)]
    return cut[0] or "<end of text>", cut[1] or "<end of text>"


class Recorder:
    def __init__(self) -> None:
        self.events: list[dict] = []

    def call(self, kind: str, request: Any, do: Callable[[], Any]) -> Any:
        saved = json.loads(json.dumps(scrub(request)))  # a copy: the agent keeps editing its list
        began = time.perf_counter()
        response = do()
        ms = round((time.perf_counter() - began) * 1000)
        self.events.append(
            {"kind": kind, "request": saved, "response": scrub(response), "took_ms": ms}
        )
        return response

    def save(self, path: Path) -> None:
        path.write_text(json.dumps({"version": 1, "events": self.events}, indent=1) + "\n", "utf-8")


class Player:
    """Use as a context manager, so events that were never replayed are reported too."""

    def __init__(self, path: Path) -> None:
        self.events = json.loads(path.read_text("utf-8"))["events"]
        self.position = 0

    def call(self, kind: str, request: Any, do: Callable[[], Any]) -> Any:
        step = self.position + 1
        if self.position == len(self.events):
            raise Divergence(f"step {step}: extra {kind} call after the end of the recording")
        event = self.events[self.position]
        if event["kind"] != kind:
            raise Divergence(f"step {step}: recorded a {event['kind']} call, got a {kind} call")
        actual = json.loads(json.dumps(scrub(request)))
        if found := first_difference(event["request"], actual):
            where, old, new = found
            old, new = excerpt(old, new)
            raise Divergence(
                f"step {step}, {kind} request, {where}\n  recorded: {old}\n  now:      {new}"
            )
        self.position += 1
        return event["response"]

    def __enter__(self) -> Player:
        return self

    def __exit__(self, error_type, *_) -> None:
        left = len(self.events) - self.position
        if error_type is None and left:
            kind = self.events[self.position]["kind"]
            raise Divergence(
                f"step {self.position + 1}: the run ended early, "
                f"{left} recorded call(s) not made, next was a {kind} call"
            )


class OrderOnly:
    """The common shortcut: hand back recorded replies in order, whatever was asked."""

    def __init__(self, path: Path) -> None:
        events = json.loads(path.read_text("utf-8"))["events"]
        self.replies = {
            kind: iter([e["response"] for e in events if e["kind"] == kind])
            for kind in ("model", "tool")
        }

    def call(self, kind: str, request: Any, do: Callable[[], Any]) -> Any:
        return next(self.replies[kind])
