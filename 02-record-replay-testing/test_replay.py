import json
from pathlib import Path

import agent as agent_module
import pytest
from agent import DESCRIPTIONS, QUESTION, SYSTEM, Agent
from tape import Divergence, OrderOnly, Player, Recorder, excerpt, first_difference, scrub

TAPE = Path(__file__).parent / "tapes" / "checkout.json"


def replay(agent: Agent, tape: Path = TAPE) -> str:
    with Player(tape) as player:
        return agent.run(QUESTION, player)


def scripted_chat(messages, tools):
    """One tool call, then an answer that repeats the tool result."""
    if messages[-1]["role"] == "user":
        function = {"name": "get_alert", "arguments": '{"service": "checkout"}'}
        return {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "1", "function": function}],
        }
    return {"role": "assistant", "content": f"seen: {messages[-1]['content']}"}


def test_the_recorded_agent_still_behaves_the_same():
    answer = replay(Agent())
    assert "v42" in answer and "v41" in answer


def test_replay_never_runs_a_tool(monkeypatch):
    def refuse(**_):
        raise RuntimeError("a tool ran")

    monkeypatch.setitem(agent_module.TOOLS, "get_alert", refuse)
    monkeypatch.setitem(agent_module.TOOLS, "recent_deploys", refuse)
    assert replay(Agent()) == replay(Agent())


@pytest.mark.parametrize(
    ("edited", "message"),
    [
        (Agent(system=SYSTEM + " Be brief."), r"step 1, model request, messages\[0\].content"),
        (Agent(descriptions={**DESCRIPTIONS, "get_alert": "Alert."}), r"tools\[0\].*description"),
        (Agent(descriptions={"get_alert": DESCRIPTIONS["get_alert"]}), "tools length"),
        (Agent(max_result_chars=40), r"step 3, model request, messages\[3\].content"),
        (Agent(service_suffix="-prod"), r"step 2, tool request, args.service"),
        (Agent(max_model_calls=2), "ended early, 1 recorded call"),
    ],
)
def test_each_edit_is_reported_where_it_happens(edited, message):
    with pytest.raises(Divergence, match=message):
        replay(edited)


def test_replying_in_order_misses_a_wrong_tool_argument():
    edited = Agent(service_suffix="-prod")
    assert edited.run(QUESTION, OrderOnly(TAPE)) == replay(Agent())


def test_an_extra_call_is_reported(tmp_path):
    events = json.loads(TAPE.read_text("utf-8"))["events"]
    short = tmp_path / "short.json"
    short.write_text(json.dumps({"events": events[:4]}), "utf-8")
    with pytest.raises(Divergence, match="step 5: extra model call"):
        replay(Agent(), short)


def test_clock_and_keys_are_not_saved_and_do_not_cause_failures(tmp_path):
    agent = Agent(add_clock=True, system=f"{SYSTEM} Key: FAKE-KEY-0000.")
    recorder = Recorder()
    answer = agent.run(QUESTION, recorder, scripted_chat)
    path = tmp_path / "tape.json"
    recorder.save(path)
    saved = path.read_text("utf-8")
    assert "FAKE-KEY-0000" not in saved and "<secret>" in saved and "<time>" in saved
    assert replay(agent, path) == answer  # runs later, with another clock value


def test_an_error_inside_the_run_is_not_hidden_by_the_leftover_check():
    with pytest.raises(ZeroDivisionError), Player(TAPE):
        _ = 1 / 0


def test_scrub_is_stable():
    once = scrub({"a": ["at 2026-01-02T03:04:05Z", "FAKE-KEY-0000"]})
    assert once == {"a": ["at <time>", "<secret>"]} == scrub(once)


def test_first_difference_reports_missing_keys():
    assert first_difference({"a": 1}, {"a": 1, "b": 2}) == ("b", "<missing>", 2)
    assert first_difference({"a": [1]}, {"a": [1]}) is None


def test_the_report_shows_a_change_of_type():
    assert excerpt("1", 1) == ('"1"', "1")
