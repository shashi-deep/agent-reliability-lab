import pytest
from handoff import Agent, BadHandoff, Desk, Handoff, HandoffError, Reply
from plain import queue_worker, subgraph_team, undecided
from pydantic import BaseModel, ValidationError, model_validator
from shop import Ledger, TriageNeeds, first_handoff, team, undecided_team

GOOD = {"order_id": "A-7", "amount_cents": 1999}


def to_billing(facts=GOOD, **changes) -> Handoff:
    fields = {"task_id": "t", "sender": "triage", "receiver": "billing", "goal": "refund it"}
    return Handoff(**{**fields, "facts": facts, **changes})


def test_plain_shared_state_shows_all_four_faults():
    received, final = subgraph_team()
    assert "order_id" not in received and "orderId" not in received
    assert "refund_id" not in final
    assert final["done"].count("triage: read message") == 2
    ledger = Ledger()
    queue_worker(ledger, [GOOD, GOOD])
    assert len(ledger.refunds) == 2
    assert undecided(limit=50) == 50


def test_a_good_task_goes_through_once():
    ledger = Ledger()
    outcome = Desk(team(ledger)).run(first_handoff())
    assert (outcome.status, outcome.hops) == ("answered", 2)
    assert outcome.done == ("read message", "refund 1 for A-7")
    assert ledger.refunds == ["A-7 1999"]


@pytest.mark.parametrize(
    ("facts", "problem"),
    [
        ({"orderId": "A-7", "amount_cents": 1999}, "order_id: Field required.*'orderId'"),
        ({"order_id": "the broken one", "amount_cents": 1999}, "order_id: String should match"),
        ({"order_id": "A-7", "amount_cents": -5}, "amount_cents: Input should be greater"),
        ({"order_id": "A-7", "amount_cents": 9_999_999}, "amount_cents: Input should be less"),
    ],
)
def test_bad_facts_are_refused_before_any_work(facts, problem):
    ledger = Ledger()
    with pytest.raises(BadHandoff, match=problem):
        Desk(team(ledger)).deliver(to_billing(facts))
    assert ledger.refunds == []


def test_an_unknown_receiver_is_refused():
    with pytest.raises(BadHandoff, match="no agent called 'biling'"):
        Desk(team(Ledger())).deliver(to_billing(receiver="biling"))


def test_the_sender_gets_the_reason_and_can_correct_it():
    ledger = Ledger()
    outcome = Desk(team(ledger, triage_key="orderId")).run(first_handoff())
    assert (outcome.status, outcome.hops) == ("answered", 4)
    assert ledger.refunds == ["A-7 1999"]


def test_a_sender_that_added_no_facts_still_gets_to_correct_a_wrong_receiver():
    goals = []

    def triage(facts, goal):
        goals.append(goal)
        return Reply(answer="done") if goal.startswith("Refused") else Reply(hand_to="biling")

    outcome = Desk({"triage": Agent(TriageNeeds, triage)}).run(first_handoff())
    assert outcome.status == "answered"
    assert "no agent called 'biling'" in goals[1]


def test_a_rule_about_several_facts_is_reported_like_any_other():
    class Needs(BaseModel):
        start: int
        end: int

        @model_validator(mode="after")
        def in_order(self):
            if self.end < self.start:
                raise ValueError("end is before start")
            return self

    desk = Desk({"billing": Agent(Needs, lambda facts, goal: Reply(answer="done"))})
    with pytest.raises(BadHandoff, match="facts: Value error, end is before start"):
        desk.deliver(to_billing({"start": 2, "end": 1}))


def test_a_sender_that_repeats_the_mistake_is_stopped_with_the_reason():
    ledger = Ledger()
    outcome = Desk(team(ledger, triage_key="orderId", learns=False)).run(first_handoff())
    assert outcome.status == "needs a human"
    assert "loop" in outcome.text and "order_id: Field required" in outcome.text
    assert ledger.refunds == []


def test_redelivery_returns_the_saved_reply_even_if_reworded(tmp_path):
    ledger = Ledger()
    db = str(tmp_path / "desk.sqlite")
    first = Desk(team(ledger), db).deliver(to_billing())
    again = Desk(team(ledger), db).deliver(to_billing(goal="Please refund this order."))
    assert first == again
    assert len(ledger.refunds) == 1


def test_different_work_is_not_treated_as_a_repeat():
    ledger = Ledger()
    desk = Desk(team(ledger))
    desk.deliver(to_billing())
    desk.deliver(to_billing(task_id="another task"))
    desk.deliver(to_billing({**GOOD, "amount_cents": 500}))
    assert len(ledger.refunds) == 3


def test_a_crash_in_the_receiver_is_reported_as_unknown_and_not_retried():
    calls = 0

    def crash(facts, goal):
        nonlocal calls
        calls += 1
        raise ConnectionError("lost after the refund was sent")

    desk = Desk({"triage": Agent(TriageNeeds, crash)})
    with pytest.raises(ConnectionError):
        desk.run(first_handoff())
    outcome = desk.run(first_handoff())
    assert outcome.status == "needs a human" and "result is unknown" in outcome.text
    assert calls == 1


def test_ping_pong_stops_when_nothing_new_was_learned():
    outcome = Desk(undecided_team()).run(first_handoff())
    assert outcome.status == "needs a human" and "loop" in outcome.text
    assert outcome.hops == 3


def test_going_back_with_a_new_fact_is_allowed_up_to_the_hop_limit():
    seen = 0

    def learn(facts, goal):
        nonlocal seen
        seen += 1
        return Reply(facts={"attempt": seen}, hand_to="triage")

    desk = Desk({"triage": Agent(TriageNeeds, learn)}, max_hops=5)
    outcome = desk.run(first_handoff())
    assert seen == 5
    assert "more than 5 handoffs" in outcome.text


def test_a_reply_must_choose_between_answer_and_handoff():
    with pytest.raises(ValidationError):
        Reply()
    with pytest.raises(ValidationError):
        Reply(answer="done", hand_to="billing")


def test_a_handoff_has_no_room_for_unknown_fields():
    with pytest.raises(ValidationError):
        to_billing(priority="high")
    assert issubclass(BadHandoff, HandoffError)
