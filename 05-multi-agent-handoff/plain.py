"""The same work with ordinary shared state in LangGraph. Nothing here is mocked or patched."""

from operator import add
from typing import Annotated, TypedDict

from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from shop import Ledger


class Shared(TypedDict, total=False):
    order_id: str
    done: Annotated[list[str], add]


class BillingState(TypedDict, total=False):
    orderId: str  # another team, another spelling
    refund_id: str
    done: Annotated[list[str], add]


def subgraph_team() -> tuple[dict, dict]:
    """Return what billing received, and the final state of the parent graph."""
    received = {}

    def billing(state: BillingState):
        received.update(state)
        return {"refund_id": "R-1", "done": ["billing: refunded"]}

    inner = StateGraph(BillingState)
    inner.add_node("billing", billing)
    inner.add_edge(START, "billing")
    inner.add_edge("billing", END)

    outer = StateGraph(Shared)
    outer.add_node("triage", lambda _: {"order_id": "A-7", "done": ["triage: read message"]})
    outer.add_node("billing", inner.compile())
    outer.add_edge(START, "triage")
    outer.add_edge("triage", "billing")
    outer.add_edge("billing", END)
    return received, outer.compile().invoke({})


def undecided(limit: int) -> int:
    """Two agents that hand the case back and forth. Returns how many turns they took."""
    turns = 0

    def to(other: str):
        def act(_) -> Command:
            nonlocal turns
            turns += 1
            return Command(goto=other)

        return act

    graph = StateGraph(Shared)
    graph.add_node("triage", to("billing"), destinations=("billing",))
    graph.add_node("billing", to("triage"), destinations=("triage",))
    graph.add_edge(START, "triage")
    try:
        graph.compile().invoke({}, {"recursion_limit": limit})
    except GraphRecursionError:
        pass
    return turns


def queue_worker(ledger: Ledger, deliveries: list[dict]) -> None:
    """A queue that delivers at least once, and a worker that trusts it to deliver once."""
    for message in deliveries:
        ledger.refund(message["order_id"], message["amount_cents"])
