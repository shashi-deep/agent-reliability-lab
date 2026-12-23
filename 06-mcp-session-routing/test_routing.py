import asyncio

import pytest
from cluster import cluster, play_all, wait_until_open
from proxy import Proxy

OLD, NEW = "legacy", "2026-07-28"
SETUPS = {
    "round robin": {"mode": OLD},
    "sticky": {"mode": OLD, "sticky": True},
    "stateless": {"mode": OLD, "stateless": True},
    "basket id": {"mode": NEW, "handles": True},
    "sticky, B stops": {"mode": OLD, "sticky": True, "stop_one": True},
    "basket id, B stops": {"mode": NEW, "handles": True, "stop_one": True},
}


@pytest.fixture(scope="module")
def scores():
    setups = [{**setup, "shoppers": 4} for setup in SETUPS.values()]
    return dict(zip(SETUPS, asyncio.run(play_all(setups)), strict=True))


def test_round_robin_breaks_sessions(scores):
    score = scores["round robin"]
    assert score.calls_ok < score.calls and score.baskets_ok < score.baskets
    assert any("SessionNotFoundError" in error for error in score.errors)


def test_sticky_routing_fixes_it_while_every_worker_is_up(scores):
    score = scores["sticky"]
    assert (score.calls_ok, score.baskets_ok, score.sessions) == (16, 4, 4)
    assert set(score.workers) == {"A", "B"}


def test_stateless_mode_answers_every_call_but_forgets_the_basket(scores):
    score = scores["stateless"]
    assert (score.calls_ok, score.baskets_ok, score.sessions) == (16, 0, 0)


def test_the_new_protocol_with_an_explicit_id_works_on_any_worker(scores):
    score = scores["basket id"]
    assert (score.calls_ok, score.baskets_ok, score.sessions) == (16, 4, 0)
    assert set(score.workers) == {"A", "B"}


def test_losing_a_worker_loses_its_sticky_sessions(scores):
    score = scores["sticky, B stops"]
    assert (score.calls_ok, score.baskets_ok) == (12, 2)


def test_losing_a_worker_costs_nothing_when_state_is_shared(scores):
    score = scores["basket id, B stops"]
    assert (score.calls_ok, score.baskets_ok) == (16, 4)


def test_the_proxy_and_the_workers_stop_after_an_error():
    async def main():
        with pytest.raises(RuntimeError):
            async with cluster(sticky=False, stateless=False) as running:
                port = int(running.url.split(":")[2].split("/")[0])
                await wait_until_open(port)
                raise RuntimeError("example failure")
        with pytest.raises(OSError):
            await asyncio.open_connection("127.0.0.1", port)
        assert all(process.poll() is not None for process in running.processes.values())

    asyncio.run(main())


def test_sticky_choice_never_falls_back_to_a_worker_without_the_session():
    proxy = Proxy({"A": "http://a", "B": "http://b"}, sticky=True)
    proxy.owner["s1"] = "B"
    assert proxy.choose("s1") == ["B"]
    assert proxy.choose(None) == ["A", "B"]
    assert proxy.choose(None) == ["B", "A"]
