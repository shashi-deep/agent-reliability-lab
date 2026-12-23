"""A normal LangGraph tool loop, with the guard on the edge back to the model."""

import time
from collections.abc import Callable
from operator import add
from typing import Annotated, TypedDict

from guard import Limits, Price, call_with_deadline, partial_answer, why_stop
from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from langgraph.graph import END, START, StateGraph

Model = Callable[[list[AnyMessage]], AIMessage]


class State(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add]
    started_at: float
    stop: str | None


def build(model: Model, tools: dict[str, Callable[..., str]], limits: Limits | None, **compile_to):
    """With `limits=None` this is the plain loop, without a guard."""
    price = Price()

    def begin(_: State):
        return {"started_at": time.time(), "stop": None}

    def ask_model(state: State):
        return {"messages": [model(state["messages"])]}

    def run_tools(state: State):
        results = []
        for call in state["messages"][-1].tool_calls:
            name = call["name"]
            if not limits:
                text = str(tools[name](**call["args"]))
            elif name in tools:
                left = state["started_at"] + limits.seconds - time.time()
                text = call_with_deadline(tools[name], call["args"], left)
            else:
                text = f"error: no tool called {name!r}"
            results.append(ToolMessage(text, tool_call_id=call["id"], name=name))
        return {"messages": results}

    def check(state: State):
        elapsed = time.time() - state["started_at"]
        return {"stop": why_stop(state["messages"], limits, price, elapsed)}

    def finish(state: State):
        return {"messages": [AIMessage(partial_answer(state["messages"], state["stop"]))]}

    graph = StateGraph(State)
    graph.add_node("begin", begin)
    graph.add_node("model", ask_model)
    graph.add_node("tools", run_tools)
    graph.add_edge(START, "begin")
    graph.add_edge("begin", "model")
    graph.add_conditional_edges(
        "model", lambda s: "tools" if s["messages"][-1].tool_calls else END, ["tools", END]
    )
    if limits:
        graph.add_node("check", check)
        graph.add_node("finish", finish)
        graph.add_edge("tools", "check")
        graph.add_conditional_edges(
            "check", lambda s: "finish" if s["stop"] else "model", ["finish", "model"]
        )
        graph.add_edge("finish", END)
    else:
        graph.add_edge("tools", "model")
    return graph.compile(**compile_to)
