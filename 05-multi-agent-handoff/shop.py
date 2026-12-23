"""An invented shop with scripted agents. The ledger records every refund, so repeats show."""

from handoff import Agent, Handoff, Reply
from pydantic import BaseModel, Field


class Ledger:
    def __init__(self) -> None:
        self.refunds: list[str] = []

    def refund(self, order_id: str, cents: int) -> str:
        self.refunds.append(f"{order_id} {cents}")
        return f"refund {len(self.refunds)} for {order_id}"


class TriageNeeds(BaseModel):
    message: str


class BillingNeeds(BaseModel):
    order_id: str = Field(pattern=r"^A-\d+$")
    amount_cents: int = Field(gt=0, le=50_000)


def team(ledger: Ledger, triage_key: str = "order_id", learns: bool = True) -> dict[str, Agent]:
    """`triage_key` is the name triage uses for the order, right or wrong."""

    def triage(facts: TriageNeeds, goal: str) -> Reply:
        key = "order_id" if learns and goal.startswith("Refused") else triage_key
        found = {key: "A-7", "amount_cents": 1999}
        return Reply(done=("read message",), facts=found, hand_to="billing", goal="refund it")

    def billing(facts: BillingNeeds, goal: str) -> Reply:
        receipt = ledger.refund(facts.order_id, facts.amount_cents)
        return Reply(done=(receipt,), answer=f"Refunded {facts.amount_cents / 100:.2f}")

    return {"triage": Agent(TriageNeeds, triage), "billing": Agent(BillingNeeds, billing)}


def undecided_team() -> dict[str, Agent]:
    """Two agents that each think the case belongs to the other one."""

    def to(other: str) -> Agent:
        return Agent(TriageNeeds, lambda facts, goal: Reply(hand_to=other, goal="yours, I think"))

    return {"triage": to("billing"), "billing": to("triage")}


def first_handoff() -> Handoff:
    message = "Order A-7 arrived broken, please refund 19.99"
    return Handoff(
        task_id="task-1",
        sender="user",
        receiver="triage",
        goal="solve this",
        facts={"message": message},
    )
