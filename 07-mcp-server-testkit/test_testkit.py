import subprocess
import sys
import time
from pathlib import Path

import pytest
from faults import EXPECTED
from testkit import Limits, check_error, check_schema, example, run_checks

HERE = Path(__file__).parent
FAULTY = [sys.executable, str(HERE / "servers" / "faulty_server.py")]
SDK = [sys.executable, str(HERE / "servers" / "sdk_server.py")]
LIMITS = Limits(timeout=2.5, slow=0.8, exit_seconds=2)


@pytest.fixture
def changed(tmp_path):
    """The healthy server with one piece of its source replaced."""

    def make(old: str, new: str) -> list[str]:
        source = (HERE / "servers" / "faulty_server.py").read_text("utf-8")
        assert source.count(old) == 1
        path = tmp_path / "server.py"
        path.write_text(source.replace(old, new), "utf-8")
        return [sys.executable, str(path)]

    return make


@pytest.mark.parametrize("command", [FAULTY, SDK], ids=["no SDK", "official SDK"])
def test_a_healthy_server_passes_every_check(command):
    report = run_checks(command, Limits(timeout=30), {})
    assert report.failed == []
    assert report.tools == len(report.called) == 1


@pytest.mark.parametrize(("fault", "check"), EXPECTED.items())
def test_each_fault_is_caught_by_the_right_check(fault, check):
    report = run_checks([*FAULTY, fault], LIMITS, {})
    extra = {"shutdown"} if fault == "blocking-tool" else set()  # it cannot see stdin close
    assert set(report.failed) == {check} | extra


def test_a_blocked_server_is_told_apart_from_one_slow_tool():
    hanging = run_checks([*FAULTY, "hanging-tool"], LIMITS, {}).findings["speed"]
    blocking = run_checks([*FAULTY, "blocking-tool"], LIMITS, {}).findings["speed"]
    assert len(hanging) == 1
    assert "blocks the whole server" in blocking[1]


def test_the_official_sdk_keeps_print_away_from_stdout(monkeypatch):
    monkeypatch.setenv("NOISY", "1")
    assert run_checks(SDK, Limits(timeout=30), {}).findings["stdout"] == []


def test_a_tool_is_not_called_unless_it_is_read_only_or_named(changed):
    command = changed('"readOnlyHint": True', '"readOnlyHint": False')
    assert run_checks(command, LIMITS, {}).called == []
    assert run_checks(command, LIMITS, {"read_order": {"order": "A-2"}}).called == ["read_order"]


def test_a_server_that_cannot_list_its_tools_fails(changed):
    command = changed('elif method == "tools/list":', 'elif method == "never":')
    report = run_checks(command, LIMITS, {})
    assert report.failed == ["errors"]
    assert "tools/list failed: 'Method not found: tools/list'" in report.findings["errors"][0]


def test_the_time_limit_also_holds_for_an_unknown_tool(changed):
    command = changed('raise LookupError(f"Unknown tool: {name}")', "time.sleep(60)")
    began = time.monotonic()
    report = run_checks(command, Limits(timeout=2, exit_seconds=2), {})
    assert report.failed == ["speed"]
    assert time.monotonic() - began < 9  # the default limit for one answer is 10 s


def test_a_tool_that_hangs_without_arguments_is_named(changed):
    command = changed('problem = "Missing argument', 'time.sleep(60)\n        problem = "Missing')
    speed = run_checks(command, LIMITS, {}).findings["speed"]
    assert speed == ["read_order: no answer within 2.5 s"]


def test_a_request_from_the_server_is_not_taken_for_an_answer(changed):
    ping = (
        'print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "method": "ping"}), flush=True)'
    )
    command = changed(
        "    print(json.dumps(reply), flush=True)",
        f"    {ping}\n    print(json.dumps(reply), flush=True)",
    )
    assert run_checks(command, LIMITS, {}).failed == []


def test_a_command_that_is_not_a_server_fails():
    report = run_checks([sys.executable, "-c", "print('hello')"], LIMITS, {})
    assert {"speed", "stdout"} <= set(report.failed)


def test_command_line_exit_code():
    tool = [sys.executable, str(HERE / "testkit.py"), "--"]
    assert subprocess.run([*tool, *FAULTY], stdout=subprocess.DEVNULL).returncode == 0
    broken = subprocess.run([*tool, *FAULTY, "no-description"], capture_output=True, text=True)
    assert broken.returncode == 1
    assert "FAIL schema" in broken.stdout
    missing = subprocess.run([*tool, "no-such-command"], capture_output=True, text=True)
    assert missing.returncode == 2 and "cannot find the command" in missing.stderr


def test_schema_checks():
    good = {"name": "a", "description": "d", "inputSchema": {"type": "object"}}
    assert check_schema(good) == []
    bad_type = {"type": "object", "properties": {"x": {"type": "text", "description": "d"}}}
    assert "not valid JSON Schema" in check_schema({**good, "inputSchema": bad_type})[0]
    undescribed = {"type": "object", "properties": {"x": {"type": "string"}}}
    assert "'x' has no description" in check_schema({**good, "inputSchema": undescribed})[0]
    assert "name has characters" in check_schema({**good, "name": "read note"})[0]


def test_protocol_errors_and_tool_errors_both_count_as_errors():
    protocol = {"error": {"code": -32602, "message": "Unknown tool: x"}}
    tool = {"result": {"isError": True, "content": [{"type": "text", "text": "Unknown tool: x"}]}}
    assert check_error("t", protocol, ["x"]) == check_error("t", tool, ["x"]) == []


def test_example_values_follow_the_schema():
    assert example({"type": "integer", "minimum": 5}) == 5
    assert example({"enum": ["b", "c"]}) == "b"
    assert example({"type": "string", "examples": ["A-1"]}) == "A-1"
    assert example({"type": ["integer", "null"]}) == 1
    assert example({"type": "number", "minimum": 5}) == 5
    assert example({"anyOf": [{"type": "integer"}, {"type": "null"}]}) == 1
    assert example(True) == "example"
