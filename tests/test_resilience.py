"""Backend hangs and low-quality speech: the caller is never left in silence, and noise is never acted on."""
import asyncio
import time

from tests.helpers import fresh, run, verified
from app.config import settings
from app.mockbank import bank
from app.providers.stt import STTResult, looks_like_noise


def test_hung_bank_lookup_times_out_into_retry_or_transfer(monkeypatch):
    fresh()
    monkeypatch.setattr(settings, "bank_timeout_s", 0.3)

    async def go():
        conv = await verified()
        bank.FAILURES.delay_ms = 1500
        try:
            t0 = time.perf_counter()
            conv2, out = await run(["what is my balance"], conv=conv)
            return conv2, out, time.perf_counter() - t0
        finally:
            bank.FAILURES.delay_ms = 0

    conv, out, took = asyncio.run(go())
    assert took < 1.2                                   # did not wait for the hung backend
    assert "unable to reach" in out[-1].text and conv.offer["kind"] == "retry_or_transfer"
    assert "₹" not in out[-1].text                      # no balance guessed


def _res(text, conf=None, alp=None):
    return STTResult(text, "en", 100, confidence=conf, avg_logprob=alp)


def test_noise_and_unsure_transcripts_are_discarded():
    assert looks_like_noise(_res(""), 1.0) == "empty"
    assert looks_like_noise(_res("block my card", conf=0.2), 1.5) == "no_speech_probability_high"
    assert looks_like_noise(_res("block card", alp=-1.2), 1.0) == "low_confidence_short"
    assert looks_like_noise(_res("what is my balance please tell", alp=-1.5), 2.0) == "low_confidence"
    assert looks_like_noise(_res("one two three four", conf=0.9), 0.4) == "too_many_words_for_audio"


def test_agent_echo_is_not_taken_as_the_caller():
    said = "The outstanding amount on your loan is four lakh rupees"
    assert looks_like_noise(_res("outstanding amount on your loan is four lakh", conf=0.9, alp=-0.2), 2.0, agent_text=said) == "agent_echo"


def test_clear_speech_passes():
    assert looks_like_noise(_res("what is my account balance", conf=0.95, alp=-0.2), 1.8) is None
    assert looks_like_noise(_res("हाँ", conf=0.9, alp=-0.3), 0.7) is None


def test_whisper_hallucination_loop_is_discarded():
    # heard on a live call (19 Dec): nobody said this; avg_logprob -1.16 slipped under the -1.3 limit
    heard = ("So they have no license. I don't have my license. Our home is a very good license. So I'm going to take care of "
             "the phone number, and I'm not going to take care of the phone number. So I'm going to take care of the phone "
             "number. I'm going to take care of the phone number.")
    assert looks_like_noise(_res(heard, conf=1, alp=-1.16), 12.0) in ("repetition_loop", "unsure_and_repetitive")


def test_caller_repeating_themselves_is_kept():
    assert looks_like_noise(_res("And for 3 years, and for 3 years,", conf=1, alp=-0.25), 2.5) is None
    assert looks_like_noise(_res("my card is lost please block my card please block it quickly i am worried", conf=1, alp=-0.3), 5.0) is None


def test_parallel_calls_stay_separate_and_one_card_is_blocked_once():
    from tests.helpers import DEMO_ANI
    fresh()
    lines = ["block my debit card temporarily", "Anjali Sharma", "#3257", "#OTP", "yes"]

    async def both():
        return await asyncio.gather(run(lines, ani=DEMO_ANI), run(["what is my balance", "Kunjesh Mishra", "#5464", "both"], ani="8577691630"),
                                    run(lines, ani=DEMO_ANI))
    (c1, o1), (c2, o2), (c3, o3) = asyncio.run(both())
    assert len({c1.call_id, c2.call_id, c3.call_id}) == 3
    assert "0091" in o2[-1].text and "3257" not in o2[-1].text           # Kunjesh sees only his own accounts
    finals = [o1[-1].text, o3[-1].text]
    assert sum("now temporarily blocked" in f for f in finals) == 1      # the card is blocked once
    assert sum("already temporarily blocked" in f for f in finals) == 1  # the other call is told so, no second reference


def test_temporary_block_of_an_already_blocked_card_says_so():
    fresh()
    conv, out = asyncio.run(run(["block my debit card temporarily", "Anjali Sharma", "#3257", "#OTP", "yes",
                                 "block my debit card temporarily"]))
    assert "already temporarily blocked" in out[-1].text and "reference" not in out[-1].text.lower()
