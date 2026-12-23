"""Scripted models that get stuck in different ways. Hosts, prices and results are invented."""

import itertools
import time

from guard import count_tokens
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

TASK = "What do the small plans at hosts alpha, beta and gamma cost per month?"
DOCS = {
    "alpha small plan price": "alpha small plan: 4 dollars per month",
    "beta small plan price": "beta small plan: 5 dollars per month",
}


def search(query: str) -> str:
    return DOCS.get(query, "no results")


class ScriptedModel:
    """Plays `choose(turn) -> (tool, args) | answer` and reports token usage like a real model."""

    def __init__(self, choose) -> None:
        self.choose = choose
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self._history = (0, 0)  # messages already counted, and their tokens

    def __call__(self, messages: list[AnyMessage]) -> AIMessage:
        step = self.choose(self.calls)
        self.calls += 1
        counted, sent = self._history
        for message in messages[counted:]:
            sent += count_tokens(f"{message.content}{getattr(message, 'tool_calls', '')}")
        self._history = (len(messages), sent)
        reply = count_tokens(str(step))
        self.input_tokens += sent
        self.output_tokens += reply
        usage = {"input_tokens": sent, "output_tokens": reply, "total_tokens": sent + reply}
        if isinstance(step, str):
            return AIMessage(step, usage_metadata=usage)
        name, args = step
        call = {"name": name, "args": args, "id": f"call_{self.calls}"}
        return AIMessage("", tool_calls=[call], usage_metadata=usage)


def same_call(turn: int):
    """Finds two prices, then asks for the third one for ever."""
    hosts = ["alpha", "beta"]
    host = hosts[turn] if turn < len(hosts) else "gamma"
    return "search", {"query": f"{host} small plan price"}


def two_step_cycle(turn: int):
    return "search", {"query": f"{['alpha', 'beta'][turn % 2]} small plan price"}


def rephrasing(turn: int):
    """Never sends the same arguments twice, but always gets the same empty answer."""
    if turn < 2:
        return same_call(turn)
    return "search", {"query": f"gamma price attempt {turn}"}


def always_new(turn: int):
    """Every result is different, so only the budgets can stop it."""
    return "next_page", {"page": turn}


def next_page(page: int) -> str:
    return f"page {page}: " + "unrelated text " * 40


def hanging_tool(turn: int):
    return ("search", {"query": "alpha small plan price"}) if turn == 0 else ("slow_lookup", {})


def slow_lookup() -> str:
    time.sleep(30)
    return "too late"


def healthy(turn: int):
    """Polls a job whose progress changes, then answers. The guard must not touch it."""
    return ("job_status", {}) if turn < 5 else "The job is done."


def job_status_tool():
    progress = itertools.chain(["queued", "20%", "55%", "90%", "done"], itertools.repeat("done"))
    return lambda: next(progress)


def tools() -> dict:
    return {
        "search": search,
        "next_page": next_page,
        "slow_lookup": slow_lookup,
        "job_status": job_status_tool(),
    }


def start() -> dict:
    return {"messages": [HumanMessage(TASK)]}
