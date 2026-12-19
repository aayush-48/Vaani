"""Conversational, incomplete or corrected statements and multi-turn context (case study: "understand intent
and key entities ... without forcing rigid commands, and maintain context across multiple turns")."""
import asyncio

import pytest

from tests.helpers import DEMO_NAME, fresh, run
from app.core.dialogue import Conversation
from app.core.nlu_llm import _fix_aspect
from app.core.nlu_rules import NLUResult, parse
from app.mockbank import bank


@pytest.fixture(autouse=True)
def _fresh():
    fresh()
    yield
    bank.reset_runtime_state()


def go(lines):
    return asyncio.run(run(lines))


# ---------------------------------------------------------------- public rates: no verification, follow-ups keep context
@pytest.mark.parametrize("q,intent", [("What is the FD rate for senior citizens for 3 years?", "fd_info"),
                                      ("tell me the FD rate", "fd_info"),
                                      ("home loan interest rate kya hai", "loan_info"),
                                      ("savings account interest rate", "account_info")])
def test_public_rate_question_never_needs_verification_even_if_llm_says_personal(q, intent):
    assert Conversation._public_or_personal(NLUResult(intent, 0.9, {}), q).intent == "kb_question"


def test_own_product_rate_question_stays_personal():
    assert Conversation._public_or_personal(NLUResult("fd_info", 0.9, {}), "what interest is my FD earning?").intent == "fd_info"


def test_rate_follow_ups_swap_only_what_changed():
    conv, out = go(["What is the FD rate for senior citizens for 3 years?", "and for 5 years?",
                    "what about for normal customers?", "aur 2 saal ka?"])
    assert "3 years" in out[0].text and "senior" in out[0].text
    assert "5 years" in out[1].text and "senior" in out[1].text          # tenure changed, still senior
    assert "5 years" in out[2].text and "regular" in out[2].text         # still 5 years, now regular
    assert "2 साल" in out[3].text and "सामान्य" in out[3].text            # Hinglish follow-up, regular, 2 years
    assert conv.policy.auth.level == 0                                    # never asked to verify


# ---------------------------------------------------------------- corrections
def test_correction_inside_one_sentence_keeps_the_action():
    r = parse("block my debit card, no sorry, my credit card")
    assert r.intent == "card_block" and r.entities["card_kind"] == "credit"


def test_correction_while_waiting_for_otp_switches_card():
    conv, out = go(["block my debit card temporarily", DEMO_NAME, "#3257", "no wait, the credit card", "#OTP", "yes"])
    assert out[3].text.startswith("Okay, the credit card.")
    assert "credit card ending 0106" in out[4].text
    assert "credit card ending 0106 is now temporarily blocked" in out[5].text


def test_correction_at_confirmation_is_not_a_no():
    conv, out = go(["block my debit card temporarily", DEMO_NAME, "#3257", "#OTP", "no wait, the credit card", "yes"])
    assert "Okay, the credit card." in out[4].text and "credit card ending 0106" in out[4].text
    assert "credit card ending 0106 is now temporarily blocked" in out[5].text


def test_plain_no_at_confirmation_still_cancels():
    conv, out = go(["block my debit card temporarily", DEMO_NAME, "#3257", "#OTP", "no"])
    assert "blocked" not in out[-1].text.lower() or "not" in out[-1].text.lower()
    assert conv.conf is None


# ---------------------------------------------------------------- loan follow-ups in Hinglish
def test_hinglish_loan_follow_ups():
    conv, out = go(["mera loan ka EMI kitna hai", DEMO_NAME, "#3257", "aur kitna baaki hai?", "next one kab hai?"])
    assert "EMI" in out[2].text and "9,164" in out[2].text
    assert "2,46,493" in out[3].text                                      # outstanding
    assert "9,164" in out[4].text and "2027" in out[4].text               # next EMI date


def test_llm_topic_without_aspect_takes_the_rule_aspect():
    ent = {}
    _fix_aspect("loan_info", ent, NLUResult("unknown", 0.0), "next one kab hai?")
    assert ent["aspect"] == "emi"
