import sqlite3
from operator import add
from typing import Annotated, TypedDict

import pytest
from graphs import Delta, Plain, chat_graph, fan_out_graph
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from prune import prune

CONFIG = {"configurable": {"thread_id": "t"}}


@pytest.fixture
def saver():
    with SqliteSaver.from_conn_string(":memory:") as saver:
        yield saver


def chat(graph, turns=1, config=CONFIG):
    for _ in range(turns):
        graph.invoke({"messages": [("user", "How is the disk?")]}, config)


def count(saver, table="checkpoints", where="1=1"):
    return saver.conn.execute(f"SELECT count(*) FROM {table} WHERE {where}").fetchone()[0]


def stored_bytes(saver):
    return saver.conn.execute("SELECT sum(length(checkpoint)) FROM checkpoints").fetchone()[0]


def test_the_sqlite_saver_has_no_prune_of_its_own(saver):
    """A failure here means that LangGraph has added one, which should then be used instead."""
    with pytest.raises(NotImplementedError):
        saver.prune(["t"])


def test_storage_grows_much_faster_than_the_conversation(saver):
    graph = chat_graph(saver)
    chat(graph, 10)
    ten = stored_bytes(saver)
    chat(graph, 10)
    assert stored_bytes(saver) > 3.5 * ten  # twice the messages, almost four times the bytes


def test_prune_keeps_the_state_and_the_thread_continues(saver):
    graph = chat_graph(saver)
    chat(graph, 10)
    before = graph.get_state(CONFIG).values["messages"]
    result = prune(saver, "t")
    assert (result.kept, count(saver)) == (1, 1)
    assert graph.get_state(CONFIG).values["messages"] == before
    chat(graph)
    after = graph.get_state(CONFIG).values["messages"]
    assert after[:30] == before and len(after) == 33


def test_other_threads_are_not_touched(saver):
    graph = chat_graph(saver)
    other = {"configurable": {"thread_id": "other"}}
    chat(graph, 2)
    chat(graph, 2, other)
    before = count(saver, where="thread_id = 'other'")
    prune(saver, "t")
    assert count(saver, where="thread_id = 'other'") == before
    assert len(graph.get_state(other).values["messages"]) == 6


def test_keep_leaves_that_many_steps_of_history(saver):
    graph = chat_graph(saver)
    chat(graph, 5)
    prune(saver, "t", keep=3)
    history = list(graph.get_state_history(CONFIG))
    assert [len(s.values["messages"]) for s in history] == [15, 14, 13]
    assert history[-1].parent_config is None
    with pytest.raises(ValueError):
        prune(saver, "t", keep=0)


def test_a_failed_run_resumes_without_repeating_the_finished_step(saver):
    runs = {"slow_export": 0, "flaky": 0}
    graph = fan_out_graph(saver, runs)
    with pytest.raises(ConnectionError):
        graph.invoke({"rows": []}, CONFIG)
    prune(saver, "t")
    rows = graph.invoke(None, CONFIG)["rows"]
    assert runs == {"slow_export": 1, "flaky": 2}
    assert sorted(rows[:2]) == ["export", "lookup"]


def test_delta_channel_keeps_what_it_needs_to_rebuild(saver):
    graph = chat_graph(saver, Delta)
    chat(graph, 10)
    before = graph.get_state(CONFIG).values["messages"]
    result = prune(saver, "t")
    assert 1 < result.kept < 40 and result.deleted > 0
    assert graph.get_state(CONFIG).values["messages"] == before
    chat(graph)
    assert len(graph.get_state(CONFIG).values["messages"]) == 33


def test_state_is_the_same_for_every_thread_length_with_delta_channel():
    for turns in range(1, 16):
        with SqliteSaver.from_conn_string(":memory:") as saver:
            graph = chat_graph(saver, Delta)
            chat(graph, turns)
            before = graph.get_state(CONFIG).values["messages"]
            prune(saver, "t")
            assert graph.get_state(CONFIG).values["messages"] == before


class Steps(TypedDict):
    steps: Annotated[list[str], add]


def test_subgraph_calls_go_with_their_root_and_an_open_one_can_resume(saver):
    runs = {"first": 0, "second": 0}

    def first(_):
        runs["first"] += 1
        return {"steps": ["first"]}

    def second(_):
        runs["second"] += 1
        if runs["second"] == 3:
            raise ConnectionError("example outage")
        return {"steps": ["second"]}

    inner = StateGraph(Steps)
    inner.add_node("first", first)
    inner.add_node("second", second)
    inner.add_edge(START, "first")
    inner.add_edge("first", "second")
    inner.add_edge("second", END)
    outer = StateGraph(Plain)
    subgraph = inner.compile()

    def call(_, config):
        subgraph.invoke({"steps": []}, config)
        return {"messages": [("ai", "done")]}

    outer.add_node("call", call)
    outer.add_edge(START, "call")
    outer.add_edge("call", END)
    graph = outer.compile(checkpointer=saver)

    chat(graph, 2)
    assert count(saver, where="checkpoint_ns LIKE 'call:%'") > 0
    with pytest.raises(ConnectionError):
        chat(graph)
    prune(saver, "t")
    names = saver.conn.execute("SELECT DISTINCT checkpoint_ns FROM checkpoints").fetchall()
    assert len(names) == 2  # the root and the one unfinished call
    graph.invoke(None, CONFIG)
    assert runs == {"first": 3, "second": 4}  # the finished inner step did not run again


def test_an_error_rolls_everything_back(saver, monkeypatch):
    graph = chat_graph(saver)
    chat(graph, 3)
    before = count(saver), count(saver, "writes")
    saver.conn.execute(
        "CREATE TRIGGER stop BEFORE DELETE ON checkpoints BEGIN SELECT RAISE(ABORT, 'no'); END"
    )
    with pytest.raises(sqlite3.IntegrityError):
        prune(saver, "t")
    assert (count(saver), count(saver, "writes")) == before
