"""Live call 20 Dec: after blocking a card, the follow-up call asked for its status and got
"temporarily or permanently?" three times. A blocked card's status is answered, never re-blocked,
the same question is not repeated a third time, and a wrong surname does not pass the name check."""
import asyncio

import pytest

from tests.helpers import DEMO_NAME, fresh, run
from app.core.nlu_rules import name_matches
from app.mockbank import bank


@pytest.fixture(autouse=True)
def _fresh():
    fresh()
    yield
    bank.reset_runtime_state()


def call(lines, conv=None):
    return asyncio.run(run(lines, conv=conv))


def block_then_new_call():
    conv, _ = call(["block my debit card temporarily", DEMO_NAME, "#3257", "#OTP", "yes", "no", "5"])
    if not conv.ended:
        conv.finalize()
    return call(["I have a question about my debit card", DEMO_NAME, "#3257"])


def test_status_of_a_blocked_card_is_answered_with_an_unblock_offer():
    conv, out = block_then_new_call()
    assert conv.stage == "continuity_q"
    conv, out = call(["Yes, I want to know the status of it."], conv=conv)
    text = out[-1].text
    assert "already temporarily blocked" in text and "unblock" in text
    assert "temporarily, which you can undo later" not in text          # never "temporary or permanent?" again


def test_already_blocked_question_does_not_loop():
    conv, out = block_then_new_call()
    conv, out = call(["block my debit card", "It is already blocked right?", "Isn't it already blocked?"], conv=conv)
    texts = [r.text for r in out]
    assert sum("temporarily, which you can undo later" in x for x in texts) == 0
    assert any("already temporarily blocked" in x for x in texts)


def test_unblock_offer_accepted_goes_to_unblock():
    conv, out = block_then_new_call()
    conv, out = call(["what is the status of my debit card"], conv=conv)
    assert "already temporarily blocked" in out[-1].text
    conv, out = call(["yes"], conv=conv)
    assert conv.stage == "auth_otp" or ("3257" in out[-1].text and conv.stage == "confirm")   # OTP, then the unblock read-back


def test_active_card_status_question_is_answered():
    conv, out = call(["is my debit card blocked?", DEMO_NAME, "#3257"])
    text = out[-1].text
    assert "is active, it isn't blocked" in text, text


def test_same_question_is_not_asked_a_third_time():
    conv, out = call(["block my debit card", DEMO_NAME, "#3257"])
    assert conv.stage == "clarify"                                      # "temporarily or permanently?"
    seen = [r.text for r in out]
    for junk in ["hmm what", "I don't know"]:
        conv, o = call([junk], conv=conv)
        seen += [r.text for r in o]
    last = seen[-1]
    assert "connect you to an executive" in last or conv.stage != "clarify", seen[-4:]


def test_wrong_surname_is_not_accepted():
    assert not name_matches("Amit Mishra", "Amit Kumar")
    assert name_matches("Amit Kumar", "Amit Kumar") and name_matches("Yes ma'am, Amit", "Amit Kumar")
    assert name_matches("अमित कुमार", "Amit Kumar") and name_matches("Kumar Amit", "Amit Kumar")


def test_thanks_at_the_follow_up_question_keeps_the_question():
    conv, out = block_then_new_call()
    conv, out = call(["Thank you."], conv=conv)
    assert conv.stage == "continuity_q" and "Are you calling about that?" in out[-1].text
    conv, out = call(["Yes, I want to know the status of it."], conv=conv)
    assert "already temporarily blocked" in out[-1].text


def test_status_question_at_the_unblock_offer_is_not_a_yes():
    conv, out = block_then_new_call()
    conv, out = call(["Yes, I want to know the status of it.", "It is already blocked right?"], conv=conv)
    assert conv.stage == "deferred_offer" and "still temporarily blocked" in out[-1].text
    conv, out = call(["yes"], conv=conv)
    assert conv.stage == "auth_otp" or conv.stage == "confirm"                # only a real yes starts the unblock
