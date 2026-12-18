"""Call flows taken from the organiser's reference recordings (Rec1-Rec3), on dummy-data customers.

Amit Kumar (9085812759, last-4 4861) holds a Laksya credit card, like the recordings' caller.
"""
import asyncio

import pytest

from tests.helpers import fresh, run
from app.mockbank import bank

AMIT = "9085812759"


@pytest.fixture(autouse=True)
def _fresh():
    fresh()
    bank.FAILURES.force_fail = False
    yield
    bank.reset_runtime_state()


def go(lines, ani=AMIT):
    return asyncio.run(run(lines, ani=ani))


def test_first_name_only_is_accepted_and_last4_still_required():
    conv, out = go(["I wanted to know my credit card outstanding balance.", "Yes ma'am, Amit."])
    assert conv.stage == "auth_last4"
    assert conv.policy.auth.level < 2


def test_general_question_during_name_step_is_answered_not_counted_as_wrong_name():
    conv, out = go(["I wanted to know my credit card outstanding balance.",
                    "Also, ma'am, how much is the AMB requirement for Royale Savings Account?"])
    assert "1,00,000" in out[-1].text
    assert conv.stage == "auth_name"
    assert conv.policy.auth.attempts["name"] == 0


def test_wrong_name_retry_message_is_clean():
    conv, out = go(["what is my balance", "Rahul Verma"])
    assert "Thank you. May I" not in out[-1].text
    assert "doesn't match" in out[-1].text


def test_card_annual_charges_without_card_named_means_own_card():
    conv, out = go(["Ma'am, I wanted to know about the credit card annual charges.", "Amit Kumar", "#4861"])
    text = out[-1].text
    assert "Laksya" in text and "0936" in text   # names the caller's card; its fee is not in the KB -> honest + offer
    assert conv.stage == "offer"


def test_named_card_fee_is_public_kb_answer_even_after_verification():
    conv, out = go(["what is my credit card outstanding", "Amit Kumar", "#4861",
                    "Ma'am, can you tell me the annual charges of Zenith Plus credit card?"])
    assert "Zenith+" in out[-1].text and "4,999" in out[-1].text
    assert "Laksya" not in out[-1].text


def test_savings_interest_is_told_progressively():
    conv, out = go(["Also, ma'am, how much is the AMB requirement for Royale Savings Account?",
                    "And how much interest will I get?", "Yes ma'am."])
    first, rest = out[1].text, out[2].text
    assert "below 3 lakh" in first and "higher balances" in first and "6.5%" not in first
    assert "2.75%" in rest and "6.5%" in rest


def test_highest_returns_question_answers_the_top_slab():
    conv, out = go(["how much balance do I have to maintain for getting higher returns in my savings account?"])
    assert "10 lakh" in out[-1].text and "6.5%" in out[-1].text


def test_other_details_follow_up_uses_last_topic():
    conv, out = go(["I wanted to know my credit card outstanding balance.", "Amit", "#4861",
                    "Ma'am, can you tell me other details also?"])
    text = out[-1].text
    assert "credit limit" in text.lower() and "due" in text.lower()
    assert "outstanding" not in text.lower()       # already said


def test_emi_other_details():
    conv, out = go(["what's my loan balance?", "Amit Kumar", "#4861", "Can you tell me other details of my EMI also?"])
    assert "EMI is" in out[-1].text


def test_new_request_during_rating_continues_the_call():
    conv, out = go(["what is my FD rate for 1 year", "thank you", "मैम मुझे FD के बारे में बता दीजिए।"])
    assert not conv.ended


def test_bare_yes_with_nothing_pending_is_not_misunderstood():
    conv, out = go(["what is the annual fee of zenith plus card", "Yes, yes."])
    assert "didn't quite catch" not in out[-1].text


def test_hindi_vehicle_loan_answer_is_spoken_hindi():
    conv, out = go(["मैम मुझे व्हीकल लोन चाहिए था।"])
    text = out[-1].text
    assert "नई कार" in text and "17%" in text and "Car Loan" not in text
