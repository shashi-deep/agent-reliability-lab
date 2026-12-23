"""A handoff between agents that is checked, delivered once, and cannot go round in circles.

An agent never writes the handoff message itself. It returns a `Reply` with only what is new, and
the `Desk` builds the next message, so an agent cannot forget or repeat what came before it.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator


class Reply(BaseModel):
    """What one agent adds. It either answers or hands over, never both."""

    model_config = ConfigDict(extra="forbid")
    done: tuple[str, ...] = ()
    facts: dict[str, str | int] = {}
    answer: str | None = None
    hand_to: str | None = None
    goal: str = ""

    @model_validator(mode="after")
    def one_outcome(self) -> Reply:
        if (self.answer is None) == (self.hand_to is None):
            raise ValueError("set exactly one of answer and hand_to")
        return self


class Handoff(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    task_id: str
    sender: str
    receiver: str
    goal: str
    facts: dict[str, str | int]
    done: tuple[str, ...] = ()
    refusal: str = ""  # why the desk sent this back to the agent that wrote it
    trail: tuple[str, ...] = ()  # the stamps of the earlier handoffs

    def stamp(self) -> str:
        """The receiver and a hash of what it knows. The same stamp twice is a loop."""
        return f"{self.receiver}:{digest([self.facts, self.refusal])}"

    def key(self) -> str:
        """Same work, same key. The goal is left out, because a model may word it differently."""
        return digest([self.task_id, self.receiver, self.facts, self.trail])


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Agent:
    needs: type[BaseModel]
    act: Callable[[BaseModel, str], Reply]


@dataclass(frozen=True)
class Outcome:
    status: str  # "answered" or "needs a human"
    text: str
    done: tuple[str, ...]
    hops: int


class HandoffError(Exception):
    """The handoff was not carried out. The message says why."""


class BadHandoff(HandoffError):
    """The sender can fix this one and try again."""


class Desk:
    def __init__(self, agents: dict[str, Agent], db: str = ":memory:", max_hops: int = 8) -> None:
        self.agents = agents
        self.max_hops = max_hops
        self.db = sqlite3.connect(db, isolation_level=None)
        self.db.execute("CREATE TABLE IF NOT EXISTS handoffs (key TEXT PRIMARY KEY, reply TEXT)")

    def check(self, handoff: Handoff) -> BaseModel:
        agent = self.agents.get(handoff.receiver)
        if agent is None:
            raise BadHandoff(f"no agent called {handoff.receiver!r}, use one of {[*self.agents]}")
        if handoff.stamp() in handoff.trail:
            raise HandoffError(
                f"loop: {handoff.receiver} already had this task with the same facts"
            )
        if len(handoff.trail) >= self.max_hops:
            raise HandoffError(f"more than {self.max_hops} handoffs")
        try:
            return agent.needs.model_validate(handoff.facts)
        except ValidationError as error:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'facts'}: {e['msg']}" for e in error.errors()
            )
            raise BadHandoff(
                f"{handoff.receiver} cannot start: {problems}. Facts sent: {sorted(handoff.facts)}"
            ) from None

    def deliver(self, handoff: Handoff) -> Reply:
        """Run the receiver once. Delivering the same handoff again returns the saved reply."""
        facts = self.check(handoff)
        key = handoff.key()
        claimed = self.db.execute("INSERT OR IGNORE INTO handoffs VALUES (?, NULL)", (key,))
        if claimed.rowcount == 0:
            row = self.db.execute("SELECT reply FROM handoffs WHERE key = ?", (key,)).fetchone()
            if row[0] is None:
                raise HandoffError(
                    f"{handoff.receiver} started this and never finished, so the result is unknown"
                )
            return Reply.model_validate_json(row[0])
        reply = self.agents[handoff.receiver].act(facts, handoff.goal)
        self.db.execute(
            "UPDATE handoffs SET reply = ? WHERE key = ?", (reply.model_dump_json(), key)
        )
        return reply

    def run(self, handoff: Handoff) -> Outcome:
        """Follow handoffs until there is an answer or a reason to ask a human.

        A refused handoff goes back to its sender, with the reason as the new goal.
        """
        refused = ""
        while True:
            trail = (*handoff.trail, handoff.stamp())
            try:
                reply = self.deliver(handoff)
            except BadHandoff as error:
                if handoff.sender not in self.agents:
                    return Outcome("needs a human", str(error), handoff.done, len(trail))
                refused = f" Earlier: {error}"
                handoff = handoff.model_copy(
                    update={
                        "sender": "desk",
                        "receiver": handoff.sender,
                        "goal": f"Refused. {error}",
                        "refusal": str(error),
                        "trail": trail,
                    }
                )
                continue
            except HandoffError as error:
                return Outcome("needs a human", f"{error}.{refused}", handoff.done, len(trail))
            done = handoff.done + reply.done
            if reply.answer is not None:
                return Outcome("answered", reply.answer, done, len(trail))
            handoff = Handoff(
                task_id=handoff.task_id,
                sender=handoff.receiver,
                receiver=reply.hand_to,
                goal=reply.goal,
                facts={**handoff.facts, **reply.facts},
                done=done,
                trail=trail,
            )
