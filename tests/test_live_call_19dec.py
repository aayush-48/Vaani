"""Findings from the deployed-service calls of 19 Dec 2026 (CALL-20261219-152142-8F90E2, -152708-63E469)."""
import asyncio
import json
import sqlite3

from tests.helpers import fresh, run
from app.config import settings
from app.core.dialogue import _rating
from app.providers.stt import STTResult
from app.providers.tts import BaseTTS, TTSAudio
from app.providers.llm import BaseLLM


def arun(c):
    return asyncio.run(c)


def _events(call_id, typ):
    con = sqlite3.connect(settings.ops_db)
    rows = con.execute("SELECT payload FROM events WHERE call_id=? AND type=?", (call_id, typ)).fetchall()
    con.close()
    return [json.loads(r[0]) for r in rows]


def test_rating_heard_as_for_or_said_in_a_sentence():
    assert _rating("For, I'll give you a for.", in_csat=True) == "4"
    assert _rating("Får, Får", in_csat=True) == "4"
    assert _rating("I am giving you a four.", in_csat=True) == "4"
    assert _rating("Four out of five", in_csat=True) == "4"
    assert _rating("मैं पाँच दूंगा", in_csat=True) == "5"
    # not ratings
    assert _rating("talk to agent", in_csat=True) is None
    assert _rating("ek minute", in_csat=True) is None
    assert _rating("Thank you so much, bye", in_csat=False) is None
    assert _rating("Block my card ending 4 5", in_csat=True) is None


def test_sentence_rating_in_the_rating_step_ends_the_call_with_the_score():
    fresh()
    conv, out = arun(run(["What is the FD rate for senior citizens for one year?", "No, that's all, thank you."]))
    assert conv.stage == "csat"
    conv, out = arun(run(["For, I'll give you a for."], conv=conv))
    assert out[-1].end_call
    assert _events(conv.call_id, "csat")[-1]["score"] == 4


def test_rating_given_with_the_goodbye_is_not_asked_again():
    fresh()
    conv, out = arun(run(["What is the FD rate for senior citizens for one year?",
                          "No, I don't want any more help. You can end the call. I am giving you a rating of 4 on this call. Thank you."]))
    assert out[-1].end_call and "1 to 5" not in out[-1].text
    assert _events(conv.call_id, "csat")[-1]["score"] == 4


# ---------------------------------------------------------------- voice session: talking over the agent
class _WS:
    def __init__(self):
        self.sent = []

    async def send_text(self, s):
        self.sent.append(json.loads(s))

    async def send_bytes(self, b):
        self.sent.append(b[:1])


class _STT:
    name = "fake"
    available = True

    def __init__(self):
        self.next = ""

    async def transcribe(self, pcm):
        return STTResult(self.next, "en", 200, 1.0, "fake", -0.2)


class _SlowTTS(BaseTTS):
    name = "slowfake"

    async def synth(self, text, lang, rate=1.0):
        await asyncio.sleep(0.05)
        return TTSAudio(b"RIFF", text, lang, 50)


def _session():
    from app.voice.session import CallSession
    s = CallSession(_WS(), BaseLLM(), _STT(), _SlowTTS())
    return s


def test_okay_while_the_answer_is_read_out_does_not_cut_it():
    fresh()

    async def go():
        s = _session()
        await s.start("7107420369", "voice")
        long_reply = "First line of the list. Second line of the list. Third line of the list. Fourth line of the list."
        from app.core.dialogue import Reply
        task = asyncio.create_task(s.speak(Reply(lang="en", texts=[long_reply])))
        await asyncio.sleep(0.07)                          # mid-answer
        s.stt.next = "Okay."
        await s.handle_utterance(b"\0" * 32000, 0.0)
        await task
        return s
    s = arun(go())
    assert _events(s.conv.call_id, "backchannel_ignored")
    spoken = [m for m in s.ws.sent if m == b"\x01"]
    assert len(spoken) >= 5                                # greeting + all four lines were voiced
    assert not any(m.get("type") == "agent" and "you're welcome" in m.get("text", "").lower() for m in s.ws.sent if isinstance(m, dict))


def test_continue_finishes_the_answer_that_was_cut_off():
    fresh()

    async def go():
        s = _session()
        await s.start("7107420369", "voice")
        s.last_cut = ("en", ["Fourth line of the list."])
        s.stt.next = "Continue. Please continue."
        await s.handle_utterance(b"\0" * 32000, 0.0)
        return s
    s = arun(go())
    resumed = _events(s.conv.call_id, "resumed")
    assert resumed and resumed[-1]["note"] == "caller asked to continue"
    assert s.last_cut is None


# ---------------------------------------------------------------- Amit + Kunjesh calls (CALL-...-C63862, -D816B8)
from app.core.dialogue import Conversation  # noqa: E402
from app.core.nlu_llm import understand  # noqa: E402
from tests.test_voice_findings import StubLLM  # noqa: E402

AMIT, KUNJESH = "9085812759", "8577691630"


def _verified(ani, name, last4, first="What is my account balance?"):
    conv = Conversation(BaseLLM(), channel="test", ani=ani)
    conv, out = arun(run([first, name, "#" + last4], conv=conv))
    return conv, out


def _to_rating(conv):
    for line in ("No, that's all.", "No."):
        if conv.stage != "csat":
            conv, _ = arun(run([line], conv=conv))
    assert conv.stage == "csat"
    return conv


def test_hindi_five_misheard_at_the_rating_is_never_a_transfer():
    fresh()
    conv, _ = _verified(AMIT, "Amit Kumar", "4861", "Mera loan kitna baaki hai?")
    conv = _to_rating(conv)
    conv.llm = StubLLM("frustration")                       # what the LLM said to "Pachi! Pachi!"
    conv, out = arun(run(["My Pats, DETAU. Pats, Pats."], conv=conv))
    assert conv.stage == "csat" and not conv.transferred     # asked again, not transferred
    assert "keypad" in out[-1].text.lower() or "कीपैड" in out[-1].text
    conv, out = arun(run(["Pátio, Pátio, Pátio."], conv=conv))
    assert out[-1].end_call and not conv.transferred
    assert _events(conv.call_id, "csat")[-1]["score"] == 5


def test_rating_step_still_lets_a_real_request_through():
    fresh()
    conv, _ = _verified(AMIT, "Amit Kumar", "4861", "Mera loan kitna baaki hai?")
    conv = _to_rating(conv)
    conv.llm = StubLLM("cc_info", aspect="outstanding")
    conv, out = arun(run(["Actually tell me my credit card outstanding amount"], conv=conv))
    assert not out[-1].end_call and "1,24,987" in out[-1].text


def test_last_salary_gives_the_date_and_amount():
    fresh()
    res, _ = arun(understand(StubLLM("account_info", aspect="salary_account"), "Last salary kab aayi thi?", {}))
    assert res.intent == "transactions" and res.entities.get("keyword") == "Salary" and res.entities.get("limit") == 1
    conv, _ = _verified(AMIT, "Amit Kumar", "4861", "Mera loan kitna baaki hai?")
    conv, out = arun(run(["Last salary kab aayi thi?"], conv=conv))
    assert "46,599" in out[-1].text and ("13" in out[-1].text and ("Sep" in out[-1].text or "सितंबर" in out[-1].text))


def test_last_week_debits_use_last_week_even_misspelt():
    fresh()
    heard = "पिछले हाफ्ते मेरे अकाउंट से कितने पैसे कटे थे?"
    res, _ = arun(understand(StubLLM("transactions", aggregate="true", txn_type="Debit"), heard, {}))
    assert res.intent == "transactions" and res.entities.get("date_label") == "last week" and "since" in res.entities
    conv, _ = _verified(KUNJESH, "कुंजेश मिश्रा", "5464", "मेरे account में कितना balance है?")
    conv, out = arun(run(["दोनों", heard], conv=conv))
    assert "48,998" not in out[-1].text and "59,786" not in out[-1].text      # nothing from August / no all-time total


def test_romanised_both_answers_the_account_question_in_hindi():
    fresh()
    conv, out = _verified(KUNJESH, "कुंजेश मिश्रा", "5464", "मेरे account में कितना balance है?")
    assert conv.stage == "clarify" and out[-1].lang == "hi"
    conv.llm = StubLLM("account_info")                      # what the LLM said
    conv, out = arun(run(["Donokki Batado, Donokki Batado."], conv=conv))
    assert out[-1].lang == "hi" and "15,14,387" in out[-1].text and "16,79,918" in out[-1].text


def test_asking_for_hindi_repeats_the_answer_in_hindi():
    fresh()
    conv, _ = _verified(KUNJESH, "Kunjesh Mishra", "5464", "What is my account balance?")
    conv, out = arun(run(["both"], conv=conv))
    assert out[-1].lang == "en"
    conv.llm = StubLLM("kb_question")
    conv, out = arun(run(["Hindi में बताईए, Please Hindi में जानकारी दीजिये."], conv=conv))
    assert out[-1].lang == "hi" and "15,14,387" in out[-1].text and "अप्रूव्ड सोर्स" not in out[-1].text


def test_minimum_amount_after_a_card_answer_stays_on_the_card():
    res, _ = arun(understand(StubLLM("kb_question"), "minimum amount is how much the amount is?", {"last_topic": "cc"}))
    assert res.intent == "cc_info"


def test_garbled_yes_does_not_switch_a_hindi_call_to_english():
    fresh()
    conv, _ = _verified(AMIT, "Amit Kumar", "4861", "Mera loan kitna baaki hai?")
    conv, out = arun(run(["मेरे debit card पे online transactions बंद कर दो", "#OTP"], conv=conv))
    assert conv.stage == "confirm" and out[-1].lang == "hi"
    conv, out = arun(run(["Huh? Huh? Huh?"], conv=conv))
    assert out[-1].lang == "hi"


# ---------------------------------------------------------------- final calls (CALL-...-8E5C2A, -0A1BE9)
def test_llm_cannot_choose_which_card_setting_goes_off():
    # Whisper: "बन कर दो" (for बंद); LLM sent atm/pos off, ecom on -> shop and ATM payments were switched off
    heard = "मेरे debit card पर online transactions बन कर दो"
    llm = StubLLM("card_controls", card_kind="debit", changes={"atm": False, "ecom": True, "pos": False})
    res, _ = arun(understand(llm, heard, {}))
    assert "changes" not in res.entities and res.entities.get("named_channels") == ["ecom"]
    fresh()
    conv, _ = _verified(AMIT, "Amit Kumar", "4861", "Mera loan kitna baaki hai?")
    conv.llm = llm
    conv, out = arun(run([heard], conv=conv))
    assert conv.stage == "clarify" and "ऑनलाइन" in out[-1].text and "बंद" in out[-1].text and "चालू" in out[-1].text
    conv.llm = BaseLLM()
    conv, out = arun(run(["बंद कर दो", "#OTP"], conv=conv))
    confirm = _events(conv.call_id, "confirmation_requested")[-1]["params"]["changes"]
    assert confirm == [["ecom", False]]                     # online off; shop and ATM untouched


def test_every_spelling_of_last_week_whisper_produced():
    from app.core.nlu_rules import parse
    for heard in ("पिछले हफ्ते मेरे account से कितने पैसे कटे?", "पिछले हाफ्ते मेरे अकाउंट से कितने पैसे कटे थे?",
                  "पिछले आफ्ते मेरे अकाउंट से कितने पैसे कटे थे?", "पिछले हफ़्ते कितने पैसे कटे"):
        assert parse(heard).entities.get("date_label") == "last week", heard


def test_corrected_account_number_wins_while_vaani_asks_which_account():
    # recordings on the server, B12: the "which account?" question was pending and the first number was used
    fresh()
    conv, out = _verified(KUNJESH, "Kunjesh Mishra", "5464", "What is my account balance?")
    assert conv.stage == "clarify"
    conv, out = arun(run(["Tell me the balance in the account ending in 4521. Sorry, I meant 4512."], conv=conv))
    assert "4512" in out[-1].text and "4521" not in out[-1].text
