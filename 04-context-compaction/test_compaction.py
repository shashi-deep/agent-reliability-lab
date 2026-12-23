import pytest
from compaction import (
    PINS,
    Summarise,
    cut_anywhere,
    cut_at_turns,
    pin_and_cut,
    statements,
    tokens,
    valid,
    with_pins,
)
from conversation import FACTS, make_chat

SYSTEM = {"role": "system", "content": "You are an operations assistant."}
BUDGET = 2_000


def user(text):
    return {"role": "user", "content": text}


def play(chat, compact, budget=BUDGET):
    history, checks = [], []
    for message in chat:
        history.append(message)
        if message["role"] in ("user", "tool") and tokens(history) > budget:
            history = compact(history, budget)
            checks.append((tokens(history) <= budget, valid(history), history[-1] == message))
    return history, checks


def kept(history):
    text = "\n".join(m["content"] for m in history)
    return sum(fact.current in text for fact in FACTS)


@pytest.mark.parametrize("seed", range(5))
@pytest.mark.parametrize(
    "make",
    [
        lambda: cut_at_turns,
        lambda: pin_and_cut,
        lambda: Summarise(0.8, rewrite=True),
        lambda: Summarise(1.0, rewrite=False),
        lambda: Summarise(1.0, rewrite=False, pins=True),
    ],
)
def test_result_fits_is_valid_and_keeps_the_newest_message(make, seed):
    _, checks = play(make_chat(seed), make())
    assert len(checks) > 3
    assert all(all(check) for check in checks)


def test_cutting_anywhere_leaves_a_tool_result_without_its_call():
    _, checks = play(make_chat(0), cut_anywhere)
    assert not all(ok for _, ok, _ in checks)


def test_valid_spots_an_orphan_tool_result():
    chat = make_chat(0, turns=30)
    assert valid(chat)
    first_tool = next(i for i, m in enumerate(chat) if m["role"] == "tool")
    assert not valid(chat[first_tool:])


def test_facts_are_really_in_the_chat():
    assert kept(make_chat(3)) == len(FACTS)


def test_pins_survive_every_compaction_and_plain_cutting_does_not():
    chat = make_chat(1)
    assert kept(play(chat, cut_at_turns)[0]) == 0
    assert kept(play(chat, pin_and_cut)[0]) == 8


def test_a_summary_that_is_rewritten_loses_more_than_one_that_grows():
    rewritten = grown = 0
    for seed in range(10):
        chat = make_chat(seed)
        rewritten += kept(play(chat, Summarise(0.8, rewrite=True, seed=seed))[0])
        grown += kept(play(chat, Summarise(0.8, rewrite=False, seed=seed))[0])
    assert grown > 2 * rewritten


def test_a_perfect_summariser_loses_nothing():
    for rewrite in (True, False):
        assert kept(play(make_chat(2), Summarise(1.0, rewrite=rewrite))[0]) == len(FACTS)


def test_a_correction_replaces_the_old_pin():
    history = [SYSTEM, user("The replica port is 5433."), user("Noted.")]
    system, rest = with_pins(history)
    assert "5433" in system["content"]
    system, _ = with_pins([system, *rest, user("Actually, the replica port is 5434.")])
    pinned = system["content"].partition(PINS)[2]
    assert pinned == "- the replica port is 5434."


def test_questions_are_not_pinned():
    system, _ = with_pins([SYSTEM, user("Is the replica port open? What must I do?")])
    assert system == SYSTEM
    assert statements("The port is 1. Is it open?") == ["The port is 1."]


def test_a_statement_over_two_lines_stays_whole_when_it_is_pinned_again():
    first, _ = with_pins([SYSTEM, user("The replica\nport is 5433.")])
    again, _ = with_pins([first, user("Noted.")])
    assert again["content"].partition(PINS)[2] == "- The replica port is 5433."


@pytest.mark.parametrize(
    "compact", [cut_anywhere, cut_at_turns, pin_and_cut, Summarise(1.0, rewrite=False)]
)
def test_the_current_question_is_kept_even_if_it_does_not_fit(compact):
    question = user("What is wrong here? " + "log line " * 200)
    history = [SYSTEM, user("Hello."), {"role": "assistant", "content": "Hello."}, question]
    result = compact(history, 100)
    assert result[-1] == question
    assert user("Hello.") not in result


def test_a_chat_that_fits_is_left_alone():
    chat = make_chat(0, turns=30)
    history, checks = play(chat, pin_and_cut, budget=100_000)
    assert history == chat and not checks
