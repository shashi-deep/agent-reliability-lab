import time

import pytest
from agent_graph import build
from guard import Limits, Price, call_with_deadline, partial_answer, stale_streak, why_stop
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError
from scenarios import (
    ScriptedModel,
    always_new,
    hanging_tool,
    healthy,
    rephrasing,
    same_call,
    start,
    tools,
    two_step_cycle,
)

WIDE = Limits(model_calls=10_000, tokens=10**9, cost_usd=10**6, seconds=600, stale_results=10_000)


def run(choose, limits):
    model = ScriptedModel(choose)
    state = build(model, tools(), limits).invoke(start(), {"recursion_limit": 300})
    return model, state


def only(**limit) -> Limits:
    return Limits(**{**WIDE.__dict__, **limit})


@pytest.mark.parametrize("choose", [same_call, two_step_cycle, rephrasing])
def test_loops_without_new_information_are_stopped(choose):
    model, state = run(choose, only(stale_results=3))
    assert "no new information" in state["stop"]
    assert model.calls <= 6


@pytest.mark.parametrize("choose", [same_call, two_step_cycle, rephrasing, always_new])
def test_without_the_guard_the_same_agents_only_end_in_an_exception(choose):
    with pytest.raises(GraphRecursionError):
        build(ScriptedModel(choose), tools(), None).invoke(start(), {"recursion_limit": 300})


def test_model_call_limit():
    model, state = run(always_new, only(model_calls=7))
    assert model.calls == 7
    assert "model call limit" in state["stop"]


@pytest.mark.parametrize("limit", [2_000, 5_000, 20_000])
def test_token_limit_is_checked_before_it_is_passed(limit):
    model, state = run(always_new, only(tokens=limit))
    assert "token limit" in state["stop"]
    assert limit / 4 < model.input_tokens + model.output_tokens <= limit


def test_cost_limit_is_checked_before_it_is_passed():
    model, state = run(always_new, only(cost_usd=0.01))
    assert "cost limit" in state["stop"]
    assert Price().of(model.input_tokens, model.output_tokens) <= 0.01


def test_a_hanging_tool_cannot_hold_the_run():
    began = time.perf_counter()
    _, state = run(hanging_tool, only(seconds=0.5))
    assert time.perf_counter() - began < 5
    assert "time limit" in state["stop"]
    assert "alpha small plan: 4 dollars" in state["messages"][-1].content


def test_a_healthy_polling_agent_is_left_alone():
    model, state = run(healthy, Limits())
    assert state["stop"] is None
    assert state["messages"][-1].content == "The job is done."
    assert model.calls == 6


def test_partial_answer_lists_each_finding_once():
    _, state = run(two_step_cycle, only(stale_results=5))
    answer = state["messages"][-1].content
    assert answer.startswith("Incomplete answer.")
    assert answer.count("4 dollars") == answer.count("5 dollars") == 1


def test_partial_answer_keeps_every_result_of_a_polled_tool():
    _, state = run(healthy, only(model_calls=4))
    answer = state["messages"][-1].content
    assert all(progress in answer for progress in ("queued", "20%", "55%", "90%"))


def test_partial_answer_with_no_findings_says_so():
    messages = [HumanMessage("hi"), AIMessage("")]
    assert "Nothing useful was found." in partial_answer(messages, "a reason")


def test_budget_survives_a_crash_and_resume():
    model = ScriptedModel(always_new)
    crashed = False

    def flaky(messages):
        nonlocal crashed
        if model.calls == 4 and not crashed:
            crashed = True
            raise ConnectionError("lost the model")
        return model(messages)

    saver = InMemorySaver()
    config = {"configurable": {"thread_id": "t"}}
    limits = only(model_calls=6)
    with pytest.raises(ConnectionError):
        build(flaky, tools(), limits, checkpointer=saver).invoke(start(), config)
    state = build(flaky, tools(), limits, checkpointer=saver).invoke(None, config)
    assert "model call limit" in state["stop"]
    assert model.calls == 6  # 4 before the crash and 2 after it


def test_each_user_message_gets_a_fresh_budget():
    def reply(text):
        return ToolMessage(text, tool_call_id="x", name="search")

    first = [HumanMessage("a"), AIMessage(""), reply("same"), reply("same"), reply("same")]
    assert stale_streak(first) == 2
    assert why_stop(first, only(stale_results=2), Price(), 0)
    assert why_stop([*first, HumanMessage("b")], only(stale_results=2), Price(), 0) is None


def test_tool_errors_are_shown_to_the_model():
    assert call_with_deadline(lambda: 1 / 0, {}, 1).startswith("error: ZeroDivisionError")


def test_a_tool_is_not_started_after_the_deadline():
    started = []
    assert call_with_deadline(lambda: started.append(1), {}, 0).startswith("error: not started")
    time.sleep(0.05)
    assert started == []


def test_a_tool_name_the_model_made_up_does_not_end_the_run():
    def choose(turn):
        return ("serach", {"query": "alpha"}) if turn == 0 else "No such tool, so I stop here."

    _, state = run(choose, Limits())
    assert "no tool called 'serach'" in state["messages"][2].content
    assert state["messages"][-1].content == "No such tool, so I stop here."
