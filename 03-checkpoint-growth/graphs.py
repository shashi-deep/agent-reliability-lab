"""Graphs used by the demo and the tests. All text is invented."""

from operator import add
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, AnyMessage
from langgraph.channels import DeltaChannel
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import _messages_delta_reducer, add_messages

REPLY = "Disk usage on the example host is steady and no action is needed today. " * 6


class Plain(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]


class Delta(TypedDict):
    messages: Annotated[
        list[AnyMessage], DeltaChannel(_messages_delta_reducer, snapshot_frequency=20)
    ]


def chat_graph(saver, schema=Plain):
    """Two model steps per user message, each adding about 430 characters."""

    def research(_):
        return {"messages": [AIMessage(REPLY)]}

    def answer(state):
        return {"messages": [AIMessage(f"{len(state['messages'])}: {REPLY}")]}

    graph = StateGraph(schema)
    graph.add_node("research", research)
    graph.add_node("answer", answer)
    graph.add_edge(START, "research")
    graph.add_edge("research", "answer")
    graph.add_edge("answer", END)
    return graph.compile(checkpointer=saver)


class Fetched(TypedDict):
    rows: Annotated[list[str], add]


def fan_out_graph(saver, runs: dict[str, int]):
    """Two parallel steps. `flaky` fails the first time, after `slow_export` has finished."""

    def slow_export(_):
        runs["slow_export"] += 1
        return {"rows": ["export"]}

    def flaky(_):
        runs["flaky"] += 1
        if runs["flaky"] == 1:
            raise ConnectionError("example outage")
        return {"rows": ["lookup"]}

    def join(state):
        return {"rows": [f"joined {sorted(state['rows'][-2:])}"]}

    graph = StateGraph(Fetched)
    graph.add_node("slow_export", slow_export)
    graph.add_node("flaky", flaky)
    graph.add_node("join", join)
    graph.add_edge(START, "slow_export")
    graph.add_edge(START, "flaky")
    graph.add_edge(["slow_export", "flaky"], "join")
    graph.add_edge("join", END)
    return graph.compile(checkpointer=saver)
