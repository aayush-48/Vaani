"""Regressions from the real-voice test (bench/audio_script.py): what speech-to-text produced from real callers,
and the LLM outputs that went wrong on it. The LLM is stubbed with the exact replies seen, so these run offline."""
import asyncio
import json

from tests.helpers import fresh, run, verified
from app.core.nlu_llm import understand
from app.core.nlu_rules import parse
from app.providers.llm import BaseLLM, LLMReply


class StubLLM(BaseLLM):
    name = "stub"

    def __init__(self, intent: str, **entities):
        self.reply = json.dumps({"intent": intent, "confidence": 0.9, "entities": entities})

    @property
    def available(self):
        return True

    async def chat(self, messages, json_mode=False, max_tokens=400, temperature=0.1):
        return LLMReply(self.reply, 5, 10, 10, "stub")


def arun(c):
    return asyncio.run(c)


def test_amount_as_text_from_llm_becomes_a_number():
    # Whisper wrote "रुपे"; rules found no amount, the LLM sent "1250" as a string and the handler crashed
    heard = "मैंने कल रात रेस्टारेंट में 1250 रुपे का पेमेंट किया था, वा सक्सेस्फुल हुआ था क्या?"
    assert parse(heard).entities.get("amount") == 1250
    res, _ = arun(understand(StubLLM("transactions", amount="₹1,250"), "payment of some amount yesterday", {}))
    assert res.entities["amount"] == 1250


def test_above_amount_from_code_replaces_llm_amount():
    res, _ = arun(understand(StubLLM("transactions", amount="5000"), "Show me all transactions above Rs. 5000 from the last 7 days.", {}))
    assert res.entities.get("min_amount") == 5000 and "amount" not in res.entities


def test_llm_cannot_guess_which_card_to_block():
    res, _ = arun(understand(StubLLM("card_block", card_kind="debit"), "मेरा कार्ड खो गया है, तुरत ब्लॉक कर दीजिये.", {}))
    assert res.intent == "card_block" and not res.entities.get("card_kind")
    res, _ = arun(understand(StubLLM("card_block", card_kind="debit"), "my credit card is lost, block it", {}))
    assert res.entities["card_kind"] == "credit"


def test_two_cards_is_a_question_not_block_all():
    heard = "रुकिये कौनसा कार्ड ब्लोक कर रहे हैं? मेरे पास दो कार्ड जैं."
    res, meta = arun(understand(StubLLM("card_block", which="all"), heard, {"pending": "card"}))
    assert res.intent == "which_card_query" and res.entities.get("which") != "all"


def test_both_accounts_is_kept_when_llm_drops_it():
    res, _ = arun(understand(StubLLM("balance"), "मेरे bank में 2 accounts है, दोनों का balance अलग अलग बता दीजिये.", {}))
    assert res.entities.get("which") == "all"


def test_upcoming_dues_across_products_is_a_summary():
    heard = "अगले साथ दिनों में मेरी कोई EMI card payment या FD maturity आने वाली है क्या?"   # सात heard as साथ
    assert parse(heard).intent == "relationship_summary"
    res, _ = arun(understand(StubLLM("loan_info"), heard, {}))
    assert res.intent == "relationship_summary"


def test_salary_credit_is_not_a_balance_question():
    res, _ = arun(understand(StubLLM("balance"), "salary credit हुई क्या? अगर नहीं हुई है तो लास salary कब आई थी?", {}))
    assert res.intent == "transactions"


def test_fd_receive_amount_is_the_payout_aspect():
    res, _ = arun(understand(StubLLM("fd_info", aspect="maturity"), "My FD is maturing next month. How much money will I receive?", {}))
    assert res.entities["aspect"] == "payout"


def test_heard_transaction_question_is_answered_end_to_end():
    fresh()
    async def go():
        conv = await verified()
        return await run(["मैंने कल रात रेस्टारेंट में 1250 रुपे का पेमेंट किया था, वा सक्सेस्फुल हुआ था क्या?"], conv=conv)
    conv, out = arun(go())
    assert out[-1].meta.get("intent") == "transactions" and "कनेक्ट" not in out[-1].text


def test_live_call_name_thanks_and_both_accounts():
    # live call 19 Dec: English caller, Whisper wrote the name in Devanagari and invented "Thank you." twice
    fresh()
    conv, out = arun(run(["What is my account balance?", "अंजली शार्मा", "#3257", "Thank you.", "Thank you.", "Show me for both of them."]))
    assert out[1].lang == "en"                                    # a name does not switch to Hindi
    assert "0001" in out[3].text and "0002" in out[3].text        # "thank you" re-asks which account
    assert conv.stage != "ended" and "₹" in out[-1].text           # the real answer is served, call goes on


def test_rating_question_does_not_swallow_a_new_request():
    fresh()
    conv, out = arun(run(["What is my account balance?", "Anjali Sharma", "#3257", "both"]))
    for _ in range(2):                         # "thanks" at "anything else?" leads to the rating question
        if conv.stage != "csat":
            conv, out = arun(run(["thank you"], conv=conv))
    assert conv.stage == "csat"
    conv, out = arun(run(["Show me my last three transactions please."], conv=conv))
    assert conv.stage != "ended" and not out[-1].end_call
    assert "₹" in out[-1].text or "transaction" in out[-1].text.lower()


def test_llm_cannot_invent_a_date_range_or_flags_for_transactions():
    # live local call 19 Dec: "Show me my last 3 transactions" came back with "last 7 days" and junk flags -> no results
    llm = StubLLM("transactions", acct_type="Digital", aggregate="false", aspect="details", block_mode="none",
                  date_label="last 7 days", relative_date="last 7 days", changes={"atm": False, "ecom": False, "pos": False})
    res, _ = arun(understand(llm, "Show me my last 3 transactions.", {}))
    e = res.entities
    assert e.get("limit") == 3 and "since" not in e and "date_label" not in e
    assert not any(k in e for k in ("aggregate", "block_mode", "changes", "acct_type"))


def test_last_three_transactions_are_listed_with_dates():
    fresh()

    async def go():
        conv = await verified()
        conv.llm = StubLLM("transactions", date_label="last 7 days", relative_date="last 7 days", aggregate="false")
        return await run(["Show me my last 3 transactions.", "both"], conv=conv)
    conv, out = arun(go())
    reply = " ".join(o.text for o in out)
    assert "don't see any" not in reply and "2026" in reply


def test_llm_cannot_choose_permanent_block():
    res, _ = arun(understand(StubLLM("card_block", block_mode="permanent", card_kind="debit"), "My debit card is missing, please block it.", {}))
    assert "block_mode" not in res.entities                     # Vaani asks temporary or permanent
    res, _ = arun(understand(StubLLM("card_block", block_mode="temporary"), "my debit card is lost, block it permanently", {}))
    assert res.entities["block_mode"] == "permanent"


def test_new_question_does_not_inherit_the_last_rate_question():
    fresh()
    conv, out = arun(run(["What is the FD interest rate for senior citizens for one year?", "And for 3 years?",
                          "What documents do I need for a personal drone?"]))
    assert "7.75" in out[1].text and "7.75" not in out[2].text


def test_thank_you_at_name_step_is_not_a_failed_attempt():
    fresh()
    conv, out = arun(run(["What is my account balance?", "Thank you.", "Anjali Sharma", "#3257"]))
    assert "doesn't match" not in out[1].text and conv.policy.auth.level >= 2


def test_llm_schema_text_as_transaction_type_is_ignored():
    # cloud call 19 Dec: the LLM copied the schema hint "Debit|Credit" as the filter -> "no matching transactions"
    res, _ = arun(understand(StubLLM("transactions", limit=3, txn_type="Debit|Credit"), "Show me my last 3 transactions.", {}))
    assert "txn_type" not in res.entities and res.entities["limit"] == 3
    res, _ = arun(understand(StubLLM("transactions", txn_type="Debit"), "did my salary get credited", {}))
    assert res.entities.get("txn_type") == "Credit" and res.entities.get("keyword") == "Salary"


def test_keypad_zero_connects_to_a_person():
    fresh()
    conv, out = arun(run(["what is the FD rate for 1 year", "#0"]))
    assert any(a["type"] == "transfer" for a in out[-1].actions) or conv.stage in ("offer", "transferred")
