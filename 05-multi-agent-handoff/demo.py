"""Four ways a handoff goes wrong, with plain shared state and then with the contract.

uv run python 05-multi-agent-handoff/demo.py
"""

from handoff import Desk
from plain import queue_worker, subgraph_team, undecided
from shop import Ledger, first_handoff, team, undecided_team


def main() -> None:
    received, final = subgraph_team()
    print("1. A field is lost (LangGraph subgraph, one side says order_id, the other orderId)")
    print(f"   plain:    billing received {sorted(received)}, no error")
    print(f"             parent ended with {sorted(final)}, so refund_id is gone too")
    ledger = Ledger()
    stuck = Desk(team(ledger, triage_key="orderId", learns=False)).run(first_handoff())
    print(f"   contract: {stuck.status}: {stuck.text}")
    print(f"             refunds made: {len(ledger.refunds)}")
    fixed = Desk(team(ledger, triage_key="orderId")).run(first_handoff())
    print(f"             if triage corrects itself: {fixed.text}, {fixed.hops} handoffs")

    print("\n2. History is duplicated (both graphs append to `done`)")
    print(f"   plain:    {final['done']}")
    outcome = Desk(team(Ledger())).run(first_handoff())
    print(f"   contract: {list(outcome.done)}")

    print("\n3. The queue delivers the billing handoff twice")
    ledger = Ledger()
    message = {"order_id": "A-7", "amount_cents": 1999}
    queue_worker(ledger, [message, message])
    print(f"   plain:    {len(ledger.refunds)} refunds")
    ledger = Ledger()
    desk = Desk(team(ledger))
    desk.run(first_handoff())
    desk.run(first_handoff())
    print(f"   contract: {len(ledger.refunds)} refund")

    print("\n4. Two agents keep handing the case to each other")
    print(f"   plain:    {undecided(limit=1000)} turns at recursion_limit=1000, then an exception")
    outcome = Desk(undecided_team()).run(first_handoff())
    print(f"   contract: {outcome.hops - 1} turns. {outcome.status}: {outcome.text}")


if __name__ == "__main__":
    main()
