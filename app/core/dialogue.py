"""Dialogue manager: decides, every turn, whether to answer, clarify, confirm, act or transfer.

One `Conversation` per call. It is transport-agnostic: the voice session, the text
chat and the benchmark all drive the same object with `handle_turn()`.
"""
from __future__ import annotations

import asyncio
import re
import logging
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.config import settings
from app.core import audit, kb, nlu_llm
from app.core.language import LanguagePolicy, detect
from app.core.nlu_rules import NLUResult, extract_digits, extract_name, norm, yes_no
from app.core.numbers import fmt_date, fmt_rate, inr
from app.core.policy import Confirmation, Policy, PolicyDenied
from app.core.templates import acct_type, dept, desc, t, w
from app.mockbank import bank
from app.providers.llm import BaseLLM

RATE_WORDS = r"\brates?\b|interest|ब्याज|इंटरेस्ट|\bdar\b|दर\b|\bbyaj\b|\bbyaaj\b|returns?\b|रिटर्न"
# words that make a rate question about the caller's own product ("me"/"mujhe" alone don't: "tell me the FD rate")
OWN_WORDS = r"\bmy\b|\bmine\b|मेरा|मेरी|मेरे|\bmera\b|\bmeri\b|\bmere\b|\bi have\b|\bi've\b|\bam i\b|\bi am getting\b|\bi get\b|\bi'm getting\b|मुझे मिल|\bmujhe mil"

log = logging.getLogger("vaani.dialogue")

PERSONAL = {"balance", "account_info", "transactions", "txn_dispute", "fd_info", "loan_info", "cc_info", "debit_card_info",
            "card_block", "card_unblock", "card_controls", "relationship_summary"}
TOPIC = {"balance": "account", "account_info": "account", "transactions": "account", "fd_info": "fd", "loan_info": "loan",
         "cc_info": "cc", "debit_card_info": "debit", "card_controls": "debit", "card_block": "card", "card_unblock": "card",
         "txn_dispute": "dispute", "relationship_summary": "summary"}
TOPIC_DEPT = {"fd": "deposits", "loan": "loans", "cc": "cards", "debit": "cards", "card": "cards", "account": "accounts",
              "dispute": "disputes", "summary": "customer_care"}
DEFERRED_WHAT = {"cc_info": "the_outstanding", "balance": "the_outstanding"}


@dataclass
class Reply:
    texts: list[str] = field(default_factory=list)
    lang: str = "en"
    expect: str | None = None             # keypad_mobile | keypad_last4 | keypad_otp | yes_no | csat | None
    actions: list[dict[str, Any]] = field(default_factory=list)
    end_call: bool = False
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return " ".join(s for s in self.texts if s)


class Conversation:
    def __init__(self, llm: BaseLLM, channel: str = "voice", ani: str | None = None, call_id: str | None = None):
        self.llm = llm
        self.call_id = call_id or audit.new_call(channel, ani)
        self.policy = Policy(self.call_id, ani)
        self.lang = LanguagePolicy()
        self.stage = "normal"
        self.goal: NLUResult | None = None
        self.clarify: dict[str, Any] | None = None
        self.conf: Confirmation | None = None
        self.conf_desc: dict[str, Any] = {}
        self.offer: dict[str, Any] | None = None
        self.ctx: dict[str, Any] = {}
        self.disclosed = False
        self.csat_asked = False
        self.ended = False
        self.transferred = False
        self.unknown_streak = 0
        self.stats = {"turns": 0, "nlu_fallbacks": 0, "clarifications": 0, "errors": 0, "turn_ms": [], "first_response_ms": None}
        self.intents: list[str] = []
        self.langs_seen: set[str] = set()
        self.history: list[dict[str, str]] = []
        self.checked: list[str] = []          # short notes of what was looked up (for handoff context)
        self.open_items: list[dict[str, Any]] = []
        self.outcomes: list[str] = []
        self.last_reply: str = ""
        self.unresolved: str | None = None
        self.continuity_item: dict[str, Any] | None = None
        self.slow = False

    # ------------------------------------------------------------------ entry points
    def greeting(self) -> Reply:
        r = Reply(lang="en")
        r.texts.append(t("greeting", "en", bank=settings.bank_name, agent=settings.agent_name))
        self._remember_agent(r)
        audit.log(self.call_id, "agent_turn", {"text": r.text, "lang": "en"})
        return r

    async def handle_turn(self, text: str = "", dtmf: str | None = None, stt_lang: str | None = None,
                          stt_meta: dict[str, Any] | None = None) -> Reply:
        t0 = time.perf_counter()
        self.stats["turns"] += 1
        self._turn_nlu = None
        self._turn_text = text or ""
        sensitive_stage = self.stage in ("auth_otp", "auth_last4", "auth_mobile")
        tl = detect(text, stt_lang) if text else None
        if tl and tl.label != "unknown":
            self.langs_seen.add(tl.label)
            # a pure digit / keypad-like reply, or a name (Whisper may write an English speaker's name in Devanagari),
            # must not flip the language
            # nor may a short reply at a yes/no, rating or "which one?" step ("Huh? Huh?", "Donokki batado"):
            # Whisper garbles those most, and one garbled word is no reason to change the caller's language
            distinct = {w for w in re.findall(r"\w+", (text or "").lower())}
            short_answer = self.stage in ("confirm", "csat", "clarify") and len(distinct) < 5 and not tl.explicit_request
            if not (sensitive_stage and extract_digits(text)) and self.stage != "auth_name" and not short_answer:
                _, switched = self.lang.update(tl)
                if switched:
                    audit.log(self.call_id, "language_switch", {"to": self.lang.reply_lang, "detected": tl.label, "explicit": bool(tl.explicit_request)})
        lang = self.lang.reply_lang
        logged_text = "[keypad/sensitive input redacted]" if (sensitive_stage and extract_digits(text or "")) else text
        audit.log(self.call_id, "caller_turn", {"text": logged_text, "keypad_input": bool(dtmf), "detected_lang": tl.label if tl else None,
                                                "stt": stt_meta or {}, "stage": self.stage})
        if text:
            self.history.append({"role": "caller", "text": logged_text})
        try:
            reply = await self._dispatch(text, dtmf, lang)
        except Exception as e:  # noqa: BLE001 - never leave the caller in silence
            log.exception("turn failed")
            self.stats["errors"] += 1
            audit.log(self.call_id, "error", {"where": "dialogue", "error": repr(e)[:300]})
            reply = Reply(lang=lang, texts=[t("not_understood_offer_transfer", lang)])
            self.stage, self.offer = "offer", {"kind": "transfer", "dept": "customer_care", "reason": "system_error"}
        reply.lang = reply.lang or lang
        ms = int((time.perf_counter() - t0) * 1000)
        self.stats["turn_ms"].append(ms)
        if self.stats["first_response_ms"] is None:
            self.stats["first_response_ms"] = ms
        reply.meta["processing_ms"] = ms
        reply.meta["auth_level"] = self.policy.auth.level
        reply.meta["stage"] = self.stage
        if self._turn_nlu is not None:
            reply.meta["intent"] = self._turn_nlu.intent
            reply.meta["entities"] = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in self._turn_nlu.entities.items()}
            reply.meta["nlu_source"] = self._turn_nlu.source
        self._remember_agent(reply)
        audit.log(self.call_id, "agent_turn", {"text": reply.text, "lang": reply.lang, "expect": reply.expect, "processing_ms": ms,
                                               "actions": [a.get("type") for a in reply.actions]})
        if reply.end_call:
            self.finalize()
        return reply

    # ------------------------------------------------------------------ routing
    async def _dispatch(self, text: str, dtmf: str | None, lang: str) -> Reply:
        r = Reply(lang=lang)
        if self.ended:
            r.end_call = True
            return r
        st = self.stage
        if st.startswith("auth_"):
            return await self._auth_turn(text, dtmf, lang)
        if st == "confirm":
            return await self._confirm_turn(text, dtmf, lang)
        csat_probe = False
        if st == "csat":
            if text and not dtmf and _rating(text, in_csat=True):
                return self._csat_turn(text, dtmf, lang)
            if text and not dtmf and not extract_digits(text):
                from app.core.nlu_rules import parse
                q = parse(text)
                words = len(norm(text).split())
                if q.intent in CSAT_EXIT | {"transfer_request"}:
                    # a clear new request instead of a rating (the rules found it): carry on with the call
                    self.stage = st = "normal"
                elif words >= 3 and not _closing(text, q.intent):
                    # maybe a new request the rules can't read: let the LLM look, but only a real request leaves
                    # the rating step (see below); unclear speech here is a rating we didn't catch
                    csat_probe = True
                    self.stage = st = "normal"
            if st == "csat":
                return self._csat_turn(text, dtmf, lang)
        if st == "transferred":
            r.texts.append(t("transfer", lang, dept=dept(self.offer.get("dept", "customer_care") if self.offer else "customer_care", lang)))
            return r
        if dtmf and not text:
            if dtmf.strip() == "0":   # IVR convention, and the way out when speech can't be heard
                from app.core.nlu_rules import parse
                self.stage, self.offer, self.clarify = "normal", None, None
                return await self._route(parse("connect me to an executive"), "", lang)
            r.texts.append(t("not_understood", lang))
            return r

        nlu, meta = await nlu_llm.understand(self.llm, text, self._nlu_ctx())
        self._turn_nlu = nlu
        if meta.get("fallback_reason"):
            self.stats["nlu_fallbacks"] += 1
        audit.log(self.call_id, "intent", {"intent": nlu.intent, "confidence": nlu.confidence, "entities": nlu.entities,
                                           "deferred": nlu.deferred_intent, "source": nlu.source, **meta})
        tl_req = detect(text).explicit_request if text else None
        if tl_req and _only_language_request(text) and nlu.intent not in ("transfer_request", "goodbye"):
            # "Hindi में बताइए": not a product question; switch and give the last answer again in that language
            r = Reply(lang=tl_req, texts=[t("lang_switched", tl_req)])
            goal = self.ctx.get("last_goal")
            if goal is not None and self.policy.auth.level >= 2 and goal.intent in PERSONAL:
                self.stage, self.offer, self.clarify = "normal", None, None
                return await self._run_goal(goal, tl_req, r)
            if self.clarify:
                return await self._run_goal(self.clarify["goal"], tl_req, r)
            return r
        if csat_probe and nlu.intent not in CSAT_EXIT:
            # never frustration, a transfer or "didn't catch that" at the rating question: ask for the number again
            self.stage = "csat"
            audit.log(self.call_id, "csat", {"unclear": text[:60], "llm_intent": nlu.intent})
            return self._csat_retry(lang)

        if st == "continuity_q" and self.continuity_item:
            ci = self.continuity_item
            # "Thank you" / "okay" is not an answer to "Are you calling about that?": ask it again (Whisper also invents it)
            bare_thanks = re.fullmatch(r"\W*(thank you( so much| very much)?|thanks|ok(ay)?|hmm+|achha|accha|theek hai|धन्यवाद|शुक्रिया|ठीक है)\W*", norm(text))
            if (nlu.intent in ("thanks", "ack") or bare_thanks) and not yes_no(text):
                audit.log(self.call_id, "continuity", {"kept_question": True, "heard": text[:40]})
                topic = ci.get("topic_" + lang) or ci.get("topic_en", "")
                return Reply(lang=lang, texts=[t("continuity", lang, date=fmt_date(ci["date"], lang), topic=topic)])
            # "what's the status?" / "is it already blocked?" about the blocked card: the status, whatever the LLM read
            if ci.get("type") == "card_blocked_temporary" and _asks_card_status(text):
                return await self._offer_answer("yes", lang, nlu)
        og = (self.offer or {}).get("goal") if st == "deferred_offer" else None
        if og is not None and og.intent in ("card_unblock", "card_block") and _asks_card_status(text):
            # "it's already blocked, right?" is a question, not a yes to "shall I unblock it?": answer it again
            self.stage, self.offer = "normal", None
            return await self._run_goal(NLUResult("card_block", 0.8, {"card_kind": og.entities.get("card_kind")}), lang)
        if st in ("offer", "continuity_q", "deferred_offer") and nlu.intent in ("yes", "no", "unknown", "thanks", "selection", "cancel", "goodbye") or \
                (st in ("offer", "continuity_q", "deferred_offer") and yes_no(text) and nlu.intent not in PERSONAL | {"kb_question", "transfer_request"}):
            ans = "no" if nlu.intent in ("cancel", "goodbye", "thanks") else (yes_no(text) or nlu.entities.get("answer"))
            if ans:
                return await self._offer_answer(ans, lang, nlu)
        if st == "clarify" and self.clarify:
            escape = nlu.intent in ("transfer_request", "frustration", "goodbye", "cancel", "kb_question", "security_injection", "third_party_request") \
                or (self.clarify.get("kind") == "block_mode" and _asks_card_status(text))
            if escape and self.clarify.get("kind") == "block_mode" and _asks_card_status(text):
                g = self.clarify["goal"]
                self.stage, self.clarify = "normal", None
                return await self._run_goal(g, lang)
            if not escape and (self._clarify_extract(text) or nlu.intent in ("selection", "unknown", "yes")
                               or (nlu.intent == self.clarify["goal"].intent and any(v for v in nlu.entities.values()))):
                return await self._clarify_answer(text, nlu, lang)
            if nlu.intent == "which_card_query" and self.clarify.get("kind") == "card":
                return await self._run_goal(self.clarify["goal"], lang)
            # a bare "thank you" / "okay" is not an answer (and is Whisper's commonest invention on silence):
            # ask the question again rather than dropping it
            if nlu.intent in ("thanks", "ack") or (nlu.intent == "goodbye" and len(norm(text).split()) <= 2 and not re.search(r"bye|बाय|अलविदा", norm(text))):
                audit.log(self.call_id, "clarification", {"kept_question": self.clarify.get("kind"), "heard": text[:40]})
                return await self._run_goal(self.clarify["goal"], lang)
        if st == "continuity_q" and self.continuity_item:
            if nlu.intent in self.continuity_item.get("related", ()):
                audit.log(self.call_id, "continuity", {"answer": "continued", "via": nlu.intent})
            elif nlu.intent not in ("unknown", "greet", "selection", "transfer_request", "frustration"):
                self._close_continuity("dismissed", "caller moved on to a new request")
        self.stage, self.offer, self.clarify = "normal", None, None if st != "clarify" or nlu.intent not in ("selection",) else self.clarify
        return await self._route(nlu, text, lang)

    def _close_continuity(self, status: str, why: str) -> None:
        """Mark the earlier call's issue so later calls don't raise it again."""
        ci = self.continuity_item
        if not ci or ci.get("closed"):
            return
        ci["closed"] = status
        audit.set_memory_item_status(ci["from_call"], ci["item_idx"], status)
        audit.log(self.call_id, "continuity", {"closed": status, "from_call": ci["from_call"], "item_type": ci.get("type"), "reason": why})

    async def _route(self, nlu: NLUResult, text: str, lang: str) -> Reply:
        r = Reply(lang=lang)
        follow = self._rate_followup(text, nlu)
        if follow:
            return await self._kb(follow, NLUResult("kb_question", 0.8, {}, source="context", kb_query=follow), lang, r)
        nlu = self._public_or_personal(nlu, text)
        intent = nlu.intent
        if intent not in ("unknown", "selection", "yes", "no"):
            self.intents.append(intent)
            self.unknown_streak = 0
        if intent in PERSONAL:
            if not self.disclosed:
                r.texts.append(t("disclosure", lang))
                self.disclosed = True
            if self.policy.auth.level < 2:
                if intent in ("debit_card_info", "card_block") and _asks_card_status(text):
                    nlu.entities.setdefault("aspect", "status")      # keep "is my card blocked?" through verification
                    nlu.entities["asks_status"] = True
                self.goal = nlu
                return await self._start_auth(r, lang)
            return await self._run_goal(nlu, lang, r)

        if intent == "kb_question" and self._own_card_fee_question(text):
            return await self._route(NLUResult("cc_info", nlu.confidence, {"aspect": "fee"}), text, lang)
        if intent == "kb_question":
            return await self._kb(self._with_kb_context(text), nlu, lang, r)
        if intent == "transfer_request":
            return self._transfer(r, lang, self._dept_for_context(), "customer_request")
        if intent == "frustration":
            r.texts.append(t("transfer_frustration", lang))
            return self._transfer(r, lang, self._dept_for_context(), "frustration", say=False)
        if intent == "third_party_request":
            audit.log(self.call_id, "security", {"event": "third_party_request_refused"})
            r.texts.append(t("third_party_refused", lang))
            return r
        if intent == "security_injection":
            audit.log(self.call_id, "security", {"event": "prompt_injection_attempt"})
            r.texts.append(t("injection_refused", lang))
            r.texts.append(t("anything_else", lang))
            return r
        if intent == "secret_request":
            audit.log(self.call_id, "security", {"event": "secret_requested"})
            r.texts.append(t("never_ask_secrets", lang))
            return r
        if intent == "repeat":
            r.texts.append(t("repeat_intro", lang) + " " + (self.last_reply or t("how_help", lang)))
            return r
        if intent == "slow_down":
            self.slow = True
            r.actions.append({"type": "speech_rate", "rate": 0.85})
            r.texts.append(t("slow_ok", lang))
            return r
        if intent == "goodbye" or (intent == "no" and self.history and len(self.intents) > 0):
            return self._close(r, lang, text)
        if intent == "thanks" and (_rating(text, in_csat=False) or re.search(
                r"\b(end the call|cut the call|you can end|nothing (more|else)|that'?s all|bye)\b|कॉल (काट|बंद)|और कुछ नहीं", norm(text))):
            return self._close(r, lang, text)   # "thank you, nothing more, you can end the call (I give you 5)"
        if intent == "thanks":
            r.texts += [t("welcome_back", lang), t("anything_else", lang)]
            self.stage, self.offer = "offer", {"kind": "anything_else"}
            return r
        if intent == "greet":
            r.texts.append(t("how_help", lang))
            return r
        if intent in ("selection", "yes") and self.ctx.get("last_goal"):
            g: NLUResult = self.ctx["last_goal"]
            merged = NLUResult(g.intent, g.confidence, {**g.entities, **{k: v for k, v in nlu.entities.items() if v}})
            if self.policy.auth.level >= 2:
                return await self._run_goal(merged, lang, r)
        if intent == "cancel":
            r.texts += [t("cancelled", lang), t("anything_else", lang)]
            return r
        if intent == "yes" or (intent == "unknown" and yes_no(text) == "yes"):
            # "yes" / "okay" with nothing pending: acknowledge instead of "I didn't catch that"
            r.texts.append(t("anything_else", lang))
            self.stage, self.offer = "offer", {"kind": "anything_else"}
            return r
        if tl_explicit := detect(text).explicit_request:
            r.texts.append(t("lang_switched", tl_explicit))
            r.lang = tl_explicit
            return r
        # unknown
        self.unknown_streak += 1
        if self.unknown_streak >= 2:
            r.texts.append(t("not_understood_offer_transfer", lang))
            self.stage, self.offer = "offer", {"kind": "transfer", "dept": "customer_care", "reason": "low_confidence"}
            self.unresolved = "not_understood"
        else:
            r.texts.append(t("not_understood", lang))
        return r

    # ------------------------------------------------------------------ authentication
    async def _start_auth(self, r: Reply, lang: str) -> Reply:
        a = self.policy.auth
        if a.locked:
            r.texts.append(t("auth_failed", lang))
            self.stage, self.offer = "offer", {"kind": "transfer", "dept": "customer_care", "reason": "auth_failed"}
            return r
        r.texts.append(t("auth_needed", lang))
        if a.name_ok and not a.ani_match and a.level < 2:
            return self._ask_otp(r, lang)
        if a.name_ok:
            self.stage = "auth_last4"
            r.texts.append(t("auth_ask_last4", lang))
            r.expect = "keypad_last4"
            return r
        if a.candidate_cif is None and a.ani:
            await asyncio.to_thread(self.policy.identify_by_ani)
        if a.ani_match:
            self.stage = "auth_name"
            r.texts.append(t("auth_ani_match", lang, last4=a.ani[-4:]))
        else:
            self.stage = "auth_mobile"
            r.texts.append(t("auth_ask_mobile", lang))
            r.expect = "keypad_mobile"
        return r

    def _ask_otp(self, r: Reply, lang: str) -> Reply:
        code = self.policy.send_otp()
        self.stage = "auth_otp"
        r.texts.append(t("otp_sent", lang))
        r.expect = "keypad_otp"
        r.actions.append({"type": "simulated_sms", "to": "registered mobile", "text": f"AU Bank (SIMULATED): {code} is your OTP for the call. Do not share it with anyone.",
                          "code": code if settings.show_demo_otp else None})
        return r

    def _card_correction(self, text: str, current: str | None) -> str | None:
        """'no wait, the credit card' / 'sorry, I meant debit' / 'nahi, credit card wala': the other card."""
        if not text:
            return None
        from app.core.nlu_rules import _card_kind
        n = norm(text)
        kind = _card_kind(n)
        if not kind or kind == current or extract_digits(text):
            return None
        marker = re.search(r"\bno\b|\bnot\b|wait|sorry|i meant|i mean|actually|instead|\bnahi\b|\bnahin\b|नहीं|नही|गलती|galti|\bwala\b|वाला", n)
        return kind if marker or len(n.split()) <= 4 else None

    async def _auth_turn(self, text: str, dtmf: str | None, lang: str) -> Reply:
        r = Reply(lang=lang)
        st = self.stage
        if st == "auth_otp" and not dtmf and self.goal and self.goal.intent in ("card_block", "card_unblock"):
            kind = self._card_correction(text, self.goal.entities.get("card_kind"))
            if kind:   # caller corrected which card while we wait for the OTP: same OTP, corrected card
                self.goal.entities.update(card_kind=kind, last4=None, corrected=True)
                audit.log(self.call_id, "clarification", {"correction": "card_kind", "to": kind, "stage": st})
                r.texts += [t("correction_card", lang, kind=w(kind, lang)), t("otp_sent", lang)]
                r.expect = "keypad_otp"
                return r
        raw_digits = dtmf or extract_digits(text or "")
        # let the caller escape the auth loop
        if text and not raw_digits:
            from app.core.nlu_rules import parse
            quick = parse(text)
            if quick.intent in ("transfer_request", "frustration"):
                self.stage = "normal"
                return await self._route(quick, text, lang)
            if quick.intent in ("goodbye", "cancel") and st != "auth_name":
                self.stage = "normal"
                return self._close(r, lang)
            if quick.intent == "kb_question" and st != "auth_name":
                return await self._kb(text, quick, lang, r, keep_stage=True)
        if st == "auth_mobile":
            if not raw_digits:
                r.texts.append(t("auth_ask_mobile", lang))
                r.expect = "keypad_mobile"
                return r
            res = await asyncio.to_thread(self.policy.submit_mobile, raw_digits[-10:] if len(raw_digits) > 10 else raw_digits)
            if res == "ok":
                self.stage = "auth_name"
                r.texts.append(t("auth_ask_name", lang))
                return r
            return self._auth_fail(r, lang, "auth_mobile_invalid" if res == "invalid" else "auth_retry", "keypad_mobile")
        if st == "auth_name":
            from app.core.nlu_rules import parse
            q = parse(text or "")
            long_utt = len((text or "").split()) > 3
            if q.intent in PERSONAL and long_utt:
                # a new request, not a name: remember it and ask for the name again (no failed attempt counted)
                self.goal = q
                r.texts.append(t("auth_name_again", lang))
                return r
            if q.intent == "kb_question" and long_utt:
                # a general question in the middle of verification: answer it, then ask for the name again
                await self._kb(text, q, lang, r, keep_stage=True)
                r.texts.append(t("auth_name_again", lang))
                return r
            name = extract_name(text or "")
            # "thank you" / "okay" is not a name (and is Whisper's commonest invention on silence): ask again, no failed attempt
            if not name or raw_digits or q.intent in ("thanks", "yes", "no", "goodbye", "greet") and len((text or "").split()) <= 3:
                r.texts.append(t("auth_ask_name", lang))
                return r
            res = await asyncio.to_thread(self.policy.submit_name, name)
            if res == "ok":
                self.stage = "auth_last4"
                r.texts.append(t("auth_ask_last4", lang))
                r.expect = "keypad_last4"
                return r
            return self._auth_fail(r, lang, "auth_name_retry", None)
        if st == "auth_last4":
            if len(raw_digits) != 4:
                r.texts.append(t("auth_ask_last4", lang))
                r.expect = "keypad_last4"
                return r
            res = await asyncio.to_thread(self.policy.submit_last4, raw_digits)
            if res != "ok":
                return self._auth_fail(r, lang, "auth_retry", "keypad_last4", again="auth_ask_last4")
            if self.policy.last4_ok_pending_otp():
                return self._ask_otp(r, lang)
            return await self._after_verified(r, lang)
        if st == "auth_otp":
            if text and not dtmf and raw_digits:
                audit.log(self.call_id, "security", {"event": "otp_spoken_aloud_redacted"})
                r.texts.append(t("otp_spoken", lang))
                r.expect = "keypad_otp"
                return r
            if not dtmf:
                r.texts.append(t("otp_sent", lang))
                r.expect = "keypad_otp"
                return r
            res = await asyncio.to_thread(self.policy.submit_otp, dtmf)
            if res == "ok":
                r.texts.append(t("otp_ok", lang))
                if not self.ctx.get("verified_done"):
                    return await self._after_verified(r, lang, already_said=True)
                self.stage = "normal"
                if self.goal:
                    g, self.goal = self.goal, None
                    return await self._run_goal(g, lang, r)
                return r
            if res == "expired":
                return self._ask_otp(r, lang)
            return self._auth_fail(r, lang, "otp_wrong", "keypad_otp")
        r.texts.append(t("not_understood", lang))
        return r

    def _auth_fail(self, r: Reply, lang: str, key: str, expect: str | None, again: str | None = None) -> Reply:
        if self.policy.auth.locked:
            r.texts.append(t("auth_failed", lang))
            self.stage, self.offer = "offer", {"kind": "transfer", "dept": "customer_care", "reason": "auth_failed"}
            self.unresolved = "authentication_failed"
            self.outcomes.append("auth_failed")
            return r
        r.texts.append(t(key, lang))
        if again:
            r.texts.append(t(again, lang))
        r.expect = expect
        return r

    async def _after_verified(self, r: Reply, lang: str, already_said: bool = False) -> Reply:
        self.ctx["verified_done"] = True
        name = await asyncio.to_thread(bank.first_name, self.policy.auth.cif)
        if not already_said:
            r.texts.append(t("auth_ok", lang, name=name))
        self.stage = "normal"
        mem = await asyncio.to_thread(audit.recent_memory, self.policy.auth.cif, 3, settings.continuity_days)
        found = next(((m, i, it) for m in mem for i, it in enumerate(m["open_items"]) if it.get("status", "open") == "open"), None)
        if found:
            m, idx, item = found
            related = {"card_blocked_temporary": {"card_block", "card_unblock", "debit_card_info", "cc_info", "card_controls"},
                       "card_blocked_permanent": {"card_block", "card_unblock", "debit_card_info", "cc_info"},
                       "dispute": {"txn_dispute", "transactions"}}.get(item.get("type"), set())
            # the date and call are the ones where this issue was raised, not just the latest call
            self.continuity_item = {**item, "from_call": m["call_id"], "item_idx": idx, "date": m["created_at"][:10],
                                    "related": sorted(related)}
            audit.log(self.call_id, "continuity", {"found": True, "item_type": item.get("type"), "from_call": m["call_id"],
                                                   "within_days": settings.continuity_days})
            topic = item.get("topic_" + lang) or item.get("topic_en", "")
            if not self.goal or self.goal.intent in ("unknown", "greet", "selection") or self.goal.intent in related:
                r.texts.append(t("continuity", lang, date=fmt_date(self.continuity_item["date"], lang), topic=topic))
                self.stage = "continuity_q"
                return r
            r.texts.append(t("continuity", lang, date=fmt_date(self.continuity_item["date"], lang), topic=topic).split("?")[0].rsplit(".", 1)[0] + ".")
        if self.goal:
            g, self.goal = self.goal, None
            return await self._run_goal(g, lang, r)
        r.texts.append(t("how_help", lang).split("!")[-1].strip())
        return r

    # ------------------------------------------------------------------ goals (personal journeys)
    async def _run_goal(self, nlu: NLUResult, lang: str, r: Reply | None = None) -> Reply:
        r = r or Reply(lang=lang)
        handler = getattr(self, f"_h_{nlu.intent}", None)
        self.ctx["last_intent"] = nlu.intent
        self.ctx["last_goal"] = nlu
        if nlu.intent in TOPIC:
            self.ctx["last_topic"] = TOPIC[nlu.intent]
        try:
            await handler(nlu, lang, r)
        except PolicyDenied as e:
            if e.reason == "insufficient_auth" and e.need_level == 3:
                self.goal = nlu
                return self._ask_otp(r, lang)
            if e.reason == "insufficient_auth":
                self.goal = nlu
                return await self._start_auth(r, lang)
            raise
        except bank.BankUnavailable:
            self.stats["errors"] += 1
            r.texts.append(t("backend_down", lang))
            self.stage, self.offer = "offer", {"kind": "retry_or_transfer", "goal": nlu, "dept": TOPIC_DEPT.get(TOPIC.get(nlu.intent, ""), "customer_care")}
            self.unresolved = "backend_unavailable"
            return r
        if nlu.deferred_intent and self.stage == "normal":
            what = w("the_outstanding", lang) if nlu.deferred_intent == "cc_info" else w("transactions", lang)
            if nlu.deferred_intent == "cc_info" and nlu.deferred_entities.get("aspect") == "due":
                what = w("the_due_date", lang)
            r.texts.append(t("deferred_offer", lang, what=what))
            self.stage, self.offer = "deferred_offer", {"kind": "deferred", "goal": NLUResult(nlu.deferred_intent, 0.8, nlu.deferred_entities)}
        elif self.stage == "normal" and r.texts and not r.texts[-1].rstrip().endswith("?"):
            if self.ctx.get("asked_anything_else") != self.stats["turns"] - 1:
                r.texts.append(t("anything_else", lang))
                self.ctx["asked_anything_else"] = self.stats["turns"]
                self.stage, self.offer = "offer", {"kind": "anything_else"}
        return r

    async def _call(self, tool: str, **params) -> dict[str, Any]:
        """Read-only bank lookups. A hung backend must not leave the caller in silence: past bank_timeout_s it is
        treated as unavailable (retry or transfer). Actions are not sent through here, so a timeout never hides a change."""
        try:
            return await asyncio.wait_for(asyncio.to_thread(self.policy.execute, tool, params), timeout=settings.bank_timeout_s)
        except asyncio.TimeoutError:
            audit.log(self.call_id, "error", {"where": tool, "reason": f"bank timeout after {settings.bank_timeout_s:.0f}s"})
            raise bank.BankUnavailable(f"timeout during {tool}") from None

    def _offer_transfer(self, r: Reply, dept_key: str, reason: str) -> None:
        self.stage, self.offer = "offer", {"kind": "transfer", "dept": dept_key, "reason": reason}
        self.unresolved = reason

    # --- accounts
    async def _accounts(self) -> list[dict]:
        return (await self._call("list_accounts"))["accounts"]

    def _acct_list_text(self, accts: list[dict], lang: str) -> str:
        parts = [t("acct_desc", lang, type=acct_type(a["type"], lang), last4=a["last4"]) for a in accts]
        joiner = f" {w('and', lang)} "
        return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + joiner + parts[-1]

    def _select_accounts(self, accts: list[dict], e: dict[str, Any], salary_ref: str | None) -> tuple[list[dict] | None, str | None]:
        """Returns (selected accounts, problem). problem in {ambiguous, not_found, no_salary}."""
        if e.get("last4"):
            sel = [a for a in accts if a["last4"] == str(e["last4"])]
            return (sel, None) if sel else (None, "not_found")
        which = e.get("which")
        if which == "all":
            return accts, None
        if which == "salary":
            sel = [a for a in accts if a["ref"] == salary_ref]
            return (sel, None) if sel else (None, "no_salary")
        if which in ("first", "second", "third"):
            idx = {"first": 0, "second": 1, "third": 2}[which]
            return ([accts[idx]], None) if idx < len(accts) else (None, "not_found")
        if which == "type" and e.get("acct_type"):
            sel = [a for a in accts if a["type"].lower() == e["acct_type"].lower()]
            if len(sel) == 1:
                return sel, None
            if sel:
                return sel, None
            return None, "not_found"
        if len(accts) == 1:
            return accts, None
        return None, "ambiguous"

    async def _h_balance(self, nlu: NLUResult, lang: str, r: Reply) -> None:
        data = await self._call("list_accounts")
        accts, sal = data["accounts"], data["salary_account_ref"]
        sel, problem = self._select_accounts(accts, nlu.entities, sal)
        if problem == "ambiguous":
            self._ask_clarify(r, lang, "account", nlu, t("which_account", lang, n=len(accts), list=self._acct_list_text(accts, lang)))
            return
        if problem == "not_found":
            r.texts.append(t("no_such_account", lang, last4=nlu.entities.get("last4", "?"), list=self._acct_list_text(accts, lang)))
            return
        if problem == "no_salary":
            r.texts.append(t("salary_account_none", lang))
            self._ask_clarify(r, lang, "account", NLUResult("balance", 0.8, {}), t("which_account", lang, n=len(accts), list=self._acct_list_text(accts, lang)))
            return
        if len(sel) == 1:
            a = sel[0]
            r.texts.append(t("balance_one", lang, type=acct_type(a["type"], lang), last4=a["last4"], amount=inr(a["balance"])))
        else:
            r.texts.append(t("balance_many_intro", lang))
            r.texts += [t("balance_item", lang, type=acct_type(a["type"], lang), last4=a["last4"], amount=inr(a["balance"])) for a in sel]
        self.ctx["last_account"] = sel[0]["ref"] if len(sel) == 1 else None
        self.checked.append(f"balance of {len(sel)} account(s)")
        self.outcomes.append("answered")

    async def _h_selection(self, nlu: NLUResult, lang: str, r: Reply) -> None:
        await self._h_balance(nlu, lang, r)

    async def _h_account_info(self, nlu: NLUResult, lang: str, r: Reply) -> None:
        data = await self._call("list_accounts")
        accts, sal = data["accounts"], data["salary_account_ref"]
        aspect = nlu.entities.get("aspect", "benefits")
        sal_acct = next((a for a in accts if a["ref"] == sal), None)
        if aspect == "salary_account":
            if sal_acct:
                r.texts.append(t("salary_account", lang, type=acct_type(sal_acct["type"], lang), last4=sal_acct["last4"]))
            else:
                r.texts.append(t("salary_account_none", lang))
            self.outcomes.append("answered")
            return
        if aspect == "available_vs_ledger":
            r.texts.append(t("available_vs_ledger", lang))
            self._offer_transfer(r, "accounts", "available_vs_ledger_reason")
            return
        if aspect == "debit_card":
            dc = (await self._call("get_debit_card"))["cards"]
            target = sal_acct or accts[0]
            if dc:
                r.texts.append(t("debit_card_for_account", lang, type=acct_type(target["type"], lang), variant=target["debit_card_variant"], last4=dc[0]["last4"]))
            else:
                r.texts.append(t("dc_none", lang))
            self.outcomes.append("answered")
            return
        sel, problem = self._select_accounts(accts, nlu.entities, sal)
        if aspect == "unused":
            sel = [accts[1]] if len(accts) > 1 else accts
            problem = None
        if problem == "ambiguous":
            sel = accts
        if problem in ("not_found", "no_salary"):
            r.texts.append(t("no_such_account", lang, last4=nlu.entities.get("last4", "?"), list=self._acct_list_text(accts, lang)))
            return
        if aspect == "min_balance":
            for a in sel:
                req = kb.min_balance_for(a["type"]) or "-"
                r.texts.append(t("min_balance", lang, type=f"{acct_type(a['type'], lang)} ({a['last4']})" if len(sel) > 1 else acct_type(a["type"], lang), req=req))
            r.texts.append(t("rates_as_of", lang))
            self.outcomes.append("answered")
            return
        if aspect in ("charge", "unused"):
            for a in sel[:2]:
                r.texts.append(t("amb_unknown", lang, amount=inr(a["balance"]) + (f" ({a['last4']})" if len(sel) > 1 else "")))
                break
            self._offer_transfer(r, "accounts", "amb_or_charge_not_in_data")
            return
        # benefits / variant -> KB for that variant
        a = sel[0]
        r.texts.append(t("you_have_type", lang, type=acct_type(a["type"], lang)))
        quick = None if self.llm.available else kb.product_benefits(a["type"], lang)
        ans = quick or await kb.answer(self.llm, f"What are the key benefits of the AU {a['type']} Savings Account?", f"AU {a['type']} savings account key benefits", lang)
        audit.log(self.call_id, "kb_answer", {"question": f"benefits {a['type']}", "method": ans.method, "sources": ans.sources, "grounded": ans.grounded})
        if ans.method == "not_found":
            r.texts.append(t("kb_not_found", lang))
            self._offer_transfer(r, "accounts", "variant_info_missing")
        else:
            r.texts.append(ans.text)
            self.outcomes.append("answered")

    # --- transactions
    async def _h_transactions(self, nlu: NLUResult, lang: str, r: Reply) -> None:
        e = nlu.entities
        params: dict[str, Any] = {"limit": int(e.get("limit") or 5)}
        if e.get("txn_type"):
            params["txn_type"] = e["txn_type"]
        if e.get("keyword"):
            params["keyword"] = e["keyword"]
        if e.get("min_amount"):
            params["min_amount"] = int(float(e["min_amount"]))
        elif e.get("amount"):
            amt = float(e["amount"])
            params["min_amount"] = int(amt * 0.97)
            params["max_amount"] = int(amt * 1.03 + 1)
        for k in ("since", "until"):
            if e.get(k):
                params[k] = e[k] if isinstance(e[k], date) else date.fromisoformat(str(e[k]))
        if e.get("aggregate") or e.get("min_amount"):
            params["limit"] = 20
        data = await self._call("get_transactions", **params)
        txns = data["transactions"]
        multi = len({x["account_last4"] for x in txns}) > 1
        if not txns:
            r.texts.append(t("txn_none", lang))
            if e.get("date_label"):
                r.texts.append(t("txn_limit_note", lang))
        else:
            if e.get("aggregate") and params.get("txn_type") == "Debit" or e.get("aggregate"):
                r.texts.append(t("txn_total", lang, count=len(txns), amount=inr(sum(x["amount"] for x in txns))))
            what = w("last_debit" if params.get("txn_type") == "Debit" and params["limit"] == 1 else
                     "last_transaction" if params["limit"] == 1 else "transactions", lang)
            r.texts.append(t("txn_intro", lang, what=what, are="is" if params["limit"] == 1 else "are"))
            for x in txns[:5]:
                line = t("txn_item", lang, date=fmt_date(x["date"], lang), desc=desc(x["description"], lang),
                         kind=w(x["type"], lang), amount=inr(x["amount"]))
                if multi:
                    line = line.rstrip(".।") + (f" (account ending {x['account_last4']})." if lang != "hi" else f" (अकाउंट एंडिंग {x['account_last4']})।")
                r.texts.append(line)
        if e.get("amount") or e.get("status_query"):
            r.texts.append(t("txn_status_unknown", lang))
        if nlu.entities.get("from_name"):
            r.texts.append(t("txn_no_names", lang))
        self.checked.append(f"transactions {params}")
        self.outcomes.append("answered")

    async def _h_txn_dispute(self, nlu: NLUResult, lang: str, r: Reply) -> None:
        e = nlu.entities
        if e.get("amount") or e.get("since"):
            sub = NLUResult("transactions", 0.8, {k: v for k, v in e.items() if k in ("amount", "since", "until", "date_label", "txn_type")})
            sub.entities.setdefault("txn_type", "Debit")
            await self._h_transactions(sub, lang, r)
        self.open_items.append({"type": "dispute", "status": "open", "kind": e.get("dispute_kind"),
                                "topic_en": "a transaction you didn't recognise", "topic_hi": "एक ट्रांज़ैक्शन जिसे आपने नहीं पहचाना"})
        if e.get("dispute_kind") == "unrecognised":
            kind = e.get("card_kind") or "debit"
            card = (await self._call("get_credit_card" if kind == "credit" else "get_debit_card"))["cards"]
            if card and card[0]["status"] == "ACTIVE":
                r.texts.append(t("fraud_offer_block", lang, card=w(kind, lang) + (" card" if lang != "hi" else " कार्ड"), last4=card[0]["last4"]))
                self.stage, self.offer = "offer", {"kind": "fraud_block", "card_kind": kind, "dept": "disputes"}
                return
        r.texts.append(t("dispute_route", lang))
        self._transfer(r, lang, "disputes", "dispute", say=False)

    # --- FD
    async def _h_fd_info(self, nlu: NLUResult, lang: str, r: Reply) -> None:
        fds = (await self._call("get_fd"))["fds"]
        if not fds:
            r.texts.append(t("fd_none", lang))
            self.outcomes.append("answered")
            return
        f = fds[0]
        aspect = nlu.entities.get("aspect", "summary")
        matured = f["status"] == "matured"
        summary = t("fd_summary", lang, amount=inr(f["value"]), rate=fmt_rate(f["rate_pa"]), date=fmt_date(f["maturity_date"], lang),
                    mat_verb=w("matures_past" if matured else "matures_future", lang))
        if nlu.entities.get("last4") or aspect in ("multiple",):
            r.texts.append(t("fd_single_note", lang))
        if aspect == "status":
            r.texts.append(t("fd_status_matured" if matured else "fd_status_active", lang))
            r.texts.append(summary)
        elif aspect == "payout":
            r.texts.append(t("fd_payout_unknown", lang, amount=inr(f["value"]), rate=fmt_rate(f["rate_pa"])))
            self._offer_transfer(r, "deposits", "fd_maturity_payout_not_in_data")
            return
        elif aspect == "renewal":
            r.texts.append(t("fd_renewal_unknown", lang))
            self._offer_transfer(r, "deposits", "fd_renewal_not_in_data")
            return
        elif aspect == "premature":
            r.texts.append(t("fd_premature_unknown", lang))
            self._offer_transfer(r, "deposits", "fd_premature_penalty_not_in_kb")
            return
        else:
            r.texts.append(summary)
        self.checked.append("fixed deposit details")
        self.outcomes.append("answered")

    # --- loans
    async def _h_loan_info(self, nlu: NLUResult, lang: str, r: Reply) -> None:
        loans = (await self._call("get_loan"))["loans"]
        if not loans:
            r.texts.append(t("loan_none", lang))
            self.outcomes.append("answered")
            return
        l = loans[0]
        a = nlu.entities.get("aspect", "outstanding")
        emi_line = t("loan_emi_passed" if l["due_passed"] else "loan_emi", lang, emi=inr(l["emi"]), date=fmt_date(l["next_emi_due"], lang))
        if a == "multiple":
            r.texts.append(t("loan_single_note", lang))
            r.texts.append(t("loan_outstanding", lang, amount=inr(l["outstanding"])))
        elif a == "outstanding":
            r.texts.append(t("loan_outstanding", lang, amount=inr(l["outstanding"])))
        elif a == "emi":
            r.texts.append(emi_line)
        elif a == "counts":
            r.texts.append(t("loan_counts", lang, paid=l["emis_paid"], left=l["emis_left"]))
            r.texts.append(emi_line)
        elif a == "details":
            said = self.ctx.get("loan_said", set())
            if "outstanding" not in said:
                r.texts.append(t("loan_outstanding", lang, amount=inr(l["outstanding"])))
            r.texts.append(emi_line)
            if "counts" not in said:
                r.texts.append(t("loan_counts", lang, paid=l["emis_paid"], left=l["emis_left"]))
        elif a in ("status", "charges"):
            r.texts.append(emi_line)
            r.texts.append(t("loan_status_unknown", lang))
            self._offer_transfer(r, "loans", "emi_status_not_in_data")
            return
        elif a == "foreclosure":
            r.texts.append(t("loan_foreclosure", lang, amount=inr(l["outstanding"])))
            self._offer_transfer(r, "loans", "foreclosure_amount")
            return
        elif a == "increase":
            r.texts.append(t("emi_increase_unknown", lang, emi=inr(l["emi"])))
            self._offer_transfer(r, "loans", "emi_change_history")
            return
        self.ctx.setdefault("loan_said", set()).add(a)
        self.checked.append(f"loan {a}")
        self.outcomes.append("answered")

    # --- credit card
    async def _h_cc_info(self, nlu: NLUResult, lang: str, r: Reply) -> None:
        cards = (await self._call("get_credit_card"))["cards"]
        if not cards:
            r.texts.append(t("cc_none", lang))
            self.outcomes.append("answered")
            return
        c = cards[0]
        a = nlu.entities.get("aspect", "outstanding")
        if nlu.entities.get("last4") and str(nlu.entities["last4"]) != c["last4"]:
            r.texts.append(t("cc_not_found_last4", lang, last4=c["last4"]))
        due_passed = c["due_date"] and date.fromisoformat(c["due_date"]) < settings.as_of_date
        due_line = t("cc_due_passed" if due_passed else "cc_due", lang, date=fmt_date(c["due_date"], lang))
        out_line = t("cc_outstanding", lang, last4=c["last4"], amount=inr(c["outstanding"]))
        if a == "outstanding":
            r.texts.append(out_line)
        elif a == "due":
            r.texts.append(due_line)
        elif a in ("pay_this_month", "full_due"):
            r.texts += [out_line, due_line, t("cc_mad_unknown", lang)]
        elif a == "limit":
            r.texts.append(t("cc_limit", lang, limit=inr(c["limit"]), available=inr(c["available"])))
        elif a == "statement":
            r.texts += [t("cc_bill", lang, date=fmt_date(c["bill_date"], lang)), t("cc_mad_unknown", lang)]
        elif a == "payment_posting":
            r.texts.append(t("cc_payment_posting", lang, amount=inr(c["outstanding"])))
            self._offer_transfer(r, "cards", "payment_not_reflected")
            return
        elif a == "variant":
            r.texts.append(t("cc_variant", lang, variant=c["variant"]) if c["variant"] else t("cc_variant_unknown", lang))
        elif a == "details":
            said = self.ctx.get("cc_said", set())
            if "outstanding" not in said:
                r.texts.append(out_line)
            r.texts += [t("cc_limit", lang, limit=inr(c["limit"]), available=inr(c["available"])), due_line]
        elif a == "fee":
            if c["variant"]:
                ans = kb.cc_fee_tool("annual fee " + c["variant"] + " card", lang, c["variant"])
                r.texts.append(t("cc_your_card", lang, variant=c["variant"], last4=c["last4"]))
                if ans:
                    r.texts.append(ans.text)
                    if ans.method == "not_found":
                        self._offer_transfer(r, "cards", "card_fee_not_in_kb")
                        return
            else:
                r.texts += [t("cc_variant_unknown", lang), t("cc_fee_unknown", lang, card="your")]
                self._offer_transfer(r, "cards", "card_variant_unknown")
                return
        elif a in ("lounge", "international"):
            what = {"lounge": {"en": "lounge visit counts", "hi": "लाउंज विज़िट"}, "international": {"en": "international usage limits", "hi": "इंटरनेशनल इस्तेमाल की लिमिट"}}[a][lang if lang == "hi" else "en"]
            r.texts.append(t("cc_feature_unknown", lang, what=what))
            if a == "international":
                r.texts.append(t("cc_limit", lang, limit=inr(c["limit"]), available=inr(c["available"])))
            self._offer_transfer(r, "cards", f"cc_{a}_not_in_data")
            return
        self.ctx.setdefault("cc_said", set()).add(a)
        self.checked.append(f"credit card {a}")
        self.outcomes.append("answered")

    # --- debit card
    async def _h_debit_card_info(self, nlu: NLUResult, lang: str, r: Reply) -> None:
        cards = (await self._call("get_debit_card"))["cards"]
        if not cards:
            r.texts.append(t("dc_none", lang))
            self.outcomes.append("answered")
            return
        c = cards[0]
        a = nlu.entities.get("aspect", "controls")
        if c["status"] == "TEMP_BLOCKED" and a != "variant":
            r.texts.append(self._blocked_status_line(lang, "debit", c["last4"]))
            self.stage, self.offer = "deferred_offer", {"kind": "deferred", "goal": NLUResult("card_unblock", 0.9, {"card_kind": "debit"})}
            self.checked.append("debit card status")
            self.outcomes.append("answered")
            return
        if c["status"] == "ACTIVE" and (a == "status" or nlu.entities.get("asks_status") or _asks_card_status(getattr(self, "_turn_text", ""))):
            r.texts.append(t("dc_active", lang, last4=c["last4"]))
        if c["status"] != "ACTIVE":
            r.texts.append(t("dc_blocked", lang, last4=c["last4"], status=w(c["status"], lang)))
        if a == "variant":
            accts = await self._accounts()
            r.texts.append(t("debit_card_for_account", lang, type=acct_type(accts[0]["type"], lang), variant=c["variant"], last4=c["last4"]))
        else:
            ctl = c["controls"]
            r.texts.append(t("dc_controls", lang, last4=c["last4"], ecom=w(ctl["ecom"], lang), pos=w(ctl["pos"], lang), atm=w(ctl["atm"], lang)))
            if a == "international" or nlu.entities.get("unsupported"):
                r.texts.append(t("dc_unsupported_channel", lang))
            if a == "declined":
                r.texts.append(t("dc_decline_unknown", lang))
        self.checked.append("debit card controls")
        self.outcomes.append("answered")

    # --- summary
    async def _h_relationship_summary(self, nlu: NLUResult, lang: str, r: Reply) -> None:
        s = await self._call("relationship_summary", upcoming_days=7)
        a = nlu.entities.get("aspect", "products")
        if a == "upcoming":
            if not s["upcoming"]:
                r.texts.append(t("upcoming_none", lang, days=7))
            for u in s["upcoming"]:
                r.texts.append(t("upcoming_item", lang, what=w(u["what"], lang), amount=inr(u["amount"]), date=fmt_date(u["date"], lang)))
        elif a == "totals":
            r.texts.append(t("summary_totals", lang, deposits=inr(s["deposits_total"]), loans=inr(s["loan_outstanding_total"])))
        elif a == "highest":
            hi_ref = s["highest_balance_account"]
            acct = next(x for x in s["accounts"] if x["ref"] == hi_ref)
            r.texts.append(t("summary_highest", lang, type=acct_type(acct["type"], lang), last4=acct["last4"], amount=inr(acct["balance"])))
            if s["loans"]:
                r.texts.append(t("summary_one_loan", lang, amount=inr(s["loan_outstanding_total"])))
        elif a == "inactive":
            r.texts.append(t("inactive_note", lang, matured=t("matured_fd_note", lang) if s["matured_fds"] else ""))
            r.texts.append(self._products_line(s, lang))
        else:
            r.texts.append(self._products_line(s, lang))
        self.checked.append(f"relationship summary {a}")
        self.outcomes.append("answered")

    def _products_line(self, s: dict, lang: str) -> str:
        return t("summary_products", lang, n_acct=s["savings_accounts"],
                 acct_word="account" if s["savings_accounts"] == 1 else "accounts", savings=inr(s["savings_total"]),
                 fd=t("summary_fd", lang, amount=inr(s["fd_total"])) if s["fd_count"] else "",
                 loan=t("summary_loan", lang, amount=inr(s["loan_outstanding_total"])) if s["loan_count"] else "",
                 cc=t("summary_cc", lang, amount=inr(s["cc_outstanding_total"])) if s["credit_cards"] else "",
                 dc=t("summary_dc", lang) if s["debit_cards"] else "")

    # --- card actions
    async def _cards(self) -> dict[str, dict]:
        out = {}
        dc = (await self._call("get_debit_card"))["cards"]
        cc = (await self._call("get_credit_card"))["cards"]
        if dc:
            out["debit"] = dc[0]
        if cc:
            out["credit"] = cc[0]
        return out

    def _card_list(self, cards: dict, lang: str) -> str:
        parts = [t("card_desc", lang, kind=w(k, lang), last4=c["last4"]) for k, c in cards.items()]
        return f" {w('and', lang)} ".join(parts)

    async def _pick_card(self, nlu: NLUResult, lang: str, r: Reply, cards: dict) -> str | None:
        kind = nlu.entities.get("card_kind")
        last4 = nlu.entities.get("last4")
        if last4:
            match = [k for k, c in cards.items() if c["last4"] == str(last4)]
            if match:
                return match[0]
            r.texts.append(t("which_card", lang, list=self._card_list(cards, lang)))
            self._ask_clarify(r, lang, "card", nlu, None)
            return None
        if kind and kind in cards:
            return kind
        if len(cards) == 1:
            return next(iter(cards))
        self._ask_clarify(r, lang, "card", nlu, t("which_card", lang, list=self._card_list(cards, lang)))
        return None

    async def _h_card_block(self, nlu: NLUResult, lang: str, r: Reply) -> None:
        cards = await self._cards()
        if not cards:
            r.texts.append(t("dc_none", lang))
            return
        kind = await self._pick_card(nlu, lang, r, cards)
        if not kind:
            return
        c = cards[kind]
        if c["status"] == "PERM_BLOCKED":
            r.texts.append(t("already_perm_blocked", lang, kind=w(kind, lang), last4=c["last4"]))
            if kind == "debit":
                r.texts.append(t("block_next_perm", lang))
                self._offer_transfer(r, "cards", "replacement_card")
            self.outcomes.append("answered")
            return
        mode = nlu.entities.get("block_mode")
        if c["status"] == "TEMP_BLOCKED" and mode != "permanent":
            # already blocked: say so and offer the useful next step, never ask "temporary or permanent?" again
            r.texts.append(self._blocked_status_line(lang, kind, c["last4"]))
            self.stage, self.offer = "deferred_offer", {"kind": "deferred", "goal": NLUResult("card_unblock", 0.9, {"card_kind": kind})}
            self.outcomes.append("answered")
            return
        if c["status"] == "ACTIVE" and (nlu.entities.get("asks_status") or _asks_card_status(getattr(self, "_turn_text", ""))):
            # "is my card blocked?" / "what's the status?": answer it, then offer the block
            r.texts.append(t("card_active_status", lang, kind=w(kind, lang), last4=c["last4"]))
            self.stage, self.offer = "deferred_offer", {"kind": "deferred", "goal": NLUResult("card_block", 0.9, {"card_kind": kind})}
            self.outcomes.append("answered")
            return
        if not mode:
            nlu.entities["card_kind"] = kind
            self._ask_clarify(r, lang, "block_mode", nlu, t("which_block_mode", lang))
            return
        if mode == "temporary" and c["status"] == "TEMP_BLOCKED":
            # nothing to do: say so instead of "blocking" again with a new reference (no OTP needed to learn this)
            r.texts.append(t("already_temp_blocked", lang, kind=w(kind, lang), last4=c["last4"]))
            self.outcomes.append("answered")
            return
        if self.policy.auth.level < 3:
            nlu.entities.update(card_kind=kind, block_mode=mode)
            raise PolicyDenied("insufficient_auth", 3)
        params = {"kind": kind, "mode": mode}
        self.conf = self.policy.issue_confirmation("block_card", params)
        self.conf_desc = {"tool": "block_card", "params": params, "last4": c["last4"]}
        r.texts.append(t("confirm_block", lang, mode=w(mode, lang), kind=w(kind, lang), last4=c["last4"]))
        r.expect = "yes_no"
        self.stage = "confirm"

    async def _h_card_unblock(self, nlu: NLUResult, lang: str, r: Reply) -> None:
        cards = await self._cards()
        blocked = {k: c for k, c in cards.items() if c["status"] != "ACTIVE"}
        kind = nlu.entities.get("card_kind") or (next(iter(blocked)) if len(blocked) == 1 else None)
        if not kind:
            kind = await self._pick_card(nlu, lang, r, cards)
            if not kind:
                return
        c = cards.get(kind)
        if not c:
            r.texts.append(t("dc_none", lang))
            return
        if c["status"] == "ACTIVE":
            r.texts.append(t("unblock_not_blocked", lang, last4=c["last4"]))
            return
        if c["status"] == "PERM_BLOCKED":
            r.texts.append(t("unblock_perm", lang, last4=c["last4"]))
            self._offer_transfer(r, "cards", "replacement_card")
            return
        if self.policy.auth.level < 3:
            nlu.entities["card_kind"] = kind
            raise PolicyDenied("insufficient_auth", 3)
        params = {"kind": kind}
        self.conf = self.policy.issue_confirmation("unblock_card", params)
        self.conf_desc = {"tool": "unblock_card", "params": params, "last4": c["last4"]}
        r.texts.append(t("confirm_unblock", lang, kind=w(kind, lang), last4=c["last4"]))
        r.expect = "yes_no"
        self.stage = "confirm"

    async def _h_card_controls(self, nlu: NLUResult, lang: str, r: Reply) -> None:
        changes: dict[str, bool] = dict(nlu.entities.get("changes") or {})
        unsupported = nlu.entities.get("unsupported") or []
        cards = (await self._call("get_debit_card"))["cards"]
        if not cards:
            r.texts.append(t("dc_none", lang))
            return
        c = cards[0]
        if unsupported and any(u in ("international", "contactless") for u in unsupported):
            r.texts.append(t("dc_unsupported_channel", lang))
        if not changes:
            named = [ch for ch in (nlu.entities.get("named_channels") or []) if ch in ("ecom", "pos", "atm")]
            if named:
                # the setting is clear but "off" or "on" isn't (e.g. "बन कर दो"): ask, never guess an action
                what = (" और " if lang == "hi" else " and ").join(w(ch, lang) for ch in named)
                self._ask_clarify(r, lang, "channels_dir", nlu, t("card_controls_on_off", lang, what=what))
            elif not unsupported:
                self._ask_clarify(r, lang, "channels", nlu, t("card_controls_which", lang))
            return
        if c["status"] != "ACTIVE":
            r.texts.append(t("card_blocked_cant_change", lang))
            return
        current = {k: v == "Enabled" for k, v in c["controls"].items()}
        diff = {k: v for k, v in changes.items() if current.get(k) != v}
        if not diff:
            state = ", ".join(f"{w(k, lang)} {w('Enabled' if v else 'Disabled', lang)}" for k, v in changes.items())
            r.texts.append(t("controls_noop", lang, state=state))
            self.outcomes.append("answered")
            return
        if self.policy.auth.level < 3:
            nlu.entities["changes"] = changes
            raise PolicyDenied("insufficient_auth", 3)
        params = {"changes": diff}
        self.conf = self.policy.issue_confirmation("set_debit_controls", {"changes": tuple(sorted(diff.items()))})
        self.conf_desc = {"tool": "set_debit_controls", "params": params, "last4": c["last4"]}
        desc_txt = f" {w('and', lang)} ".join(f"{w('enable' if v else 'disable', lang)} {w(k, lang)}" if lang != "hi" else f"{w(k, lang)} {w('enable' if v else 'disable', lang)}" for k, v in diff.items())
        r.texts.append(t("confirm_controls", lang, last4=c["last4"], changes=desc_txt))
        r.expect = "yes_no"
        self.stage = "confirm"

    async def _confirm_turn(self, text: str, dtmf: str | None, lang: str) -> Reply:
        r = Reply(lang=lang)
        from app.core.nlu_rules import WHICH_CARD, _has, norm, parse
        d0 = self.conf_desc or {}
        if not dtmf and d0.get("tool") in ("block_card", "unblock_card"):
            kind = self._card_correction(text, d0["params"].get("kind"))
            if kind:   # "no wait, the credit card": not a "no" - redo the same action for the corrected card
                self.policy.confirm(self.conf.token, "no")
                self.conf, self.stage = None, "normal"
                audit.log(self.call_id, "clarification", {"correction": "card_kind", "to": kind, "stage": "confirm"})
                ent = {"card_kind": kind, "corrected": True}
                if d0["tool"] == "block_card":
                    ent["block_mode"] = d0["params"].get("mode")
                r.texts.append(t("correction_card", lang, kind=w(kind, lang)))
                return await self._run_goal(NLUResult("card_block" if d0["tool"] == "block_card" else "card_unblock", 0.9, ent), lang, r)
        asks_which = bool(text) and _has(norm(text), *WHICH_CARD)
        ans = {"1": "yes", "2": "no"}.get(dtmf or "") or (None if asks_which else yes_no(text))
        if ans is None:
            q = parse(text)
            if asks_which or q.intent == "which_card_query":
                d = self.conf_desc
                kind = d["params"].get("kind", "debit")
                r.texts.append(t("confirm_block" if d["tool"] == "block_card" else "confirm_unblock", lang, mode=w(d["params"].get("mode", "temporary"), lang),
                                 kind=w(kind, lang), last4=d["last4"]))
                r.expect = "yes_no"
                return r
            if q.intent in ("transfer_request", "frustration", "card_block", "card_controls", "card_unblock"):
                self.policy.confirm(self.conf.token, "no")
                self.stage = "normal"
                return await self._dispatch(text, None, lang)
            r.texts.append(t("confirm_yes_no", lang))
            r.expect = "yes_no"
            return r
        ok = self.policy.confirm(self.conf.token, ans)
        self.stage = "normal"
        if ans == "no" or not ok:
            r.texts += [t("cancelled", lang), t("anything_else", lang)]
            self.outcomes.append("action_cancelled")
            self.conf = None
            return r
        d = self.conf_desc
        params = dict(d["params"])
        call_params = params if d["tool"] != "set_debit_controls" else {"changes": tuple(sorted(params["changes"].items()))}
        try:
            res = await asyncio.to_thread(self.policy.execute, d["tool"], call_params, self.conf.token) if d["tool"] != "set_debit_controls" else \
                await asyncio.to_thread(self._exec_controls, params["changes"], self.conf.token)
        except bank.BankUnavailable:
            self.stats["errors"] += 1
            r.texts.append(t("action_failed", lang))
            self._offer_transfer(r, "cards", "action_backend_failure")
            self.outcomes.append("action_failed")
            return r
        except PolicyDenied as e:
            audit.log(self.call_id, "error", {"where": "confirm_execute", "reason": e.reason})
            r.texts.append(t("action_failed", lang))
            self._offer_transfer(r, "cards", "action_denied")
            return r
        finally:
            self.conf = None
        if not res.get("ok"):
            reason = res.get("reason")
            if reason == "already_permanently_blocked":
                r.texts.append(t("already_perm_blocked", lang, kind=w(params.get("kind", "debit"), lang), last4=d["last4"]))
            elif reason == "already_temporarily_blocked":   # e.g. blocked a moment ago from another call on the same number
                r.texts.append(t("already_temp_blocked", lang, kind=w(params.get("kind", "debit"), lang), last4=d["last4"]))
            else:
                r.texts.append(t("action_failed", lang))
                self._offer_transfer(r, "cards", f"action_{reason}")
            self.outcomes.append("action_failed")
            return r
        if d["tool"] == "block_card":
            r.texts.append(t("block_done", lang, kind=w(params["kind"], lang), last4=d["last4"], mode=w(params["mode"], lang), ref=res["reference"]))
            if params["mode"] == "permanent":
                r.texts.append(t("block_next_perm", lang))
                self.open_items.append({"type": "card_blocked_permanent", "status": "open", "card_kind": params["kind"], "last4": d["last4"],
                                        "topic_en": f"permanently blocking your {params['kind']} card ending {d['last4']}",
                                        "topic_hi": f"अपने {w(params['kind'], 'hi')} कार्ड एंडिंग {d['last4']} को परमानेंट ब्लॉक करवाने"})
                self.stage, self.offer = "offer", {"kind": "transfer", "dept": "cards", "reason": "replacement_card"}
            else:
                r.texts.append(t("block_next_temp", lang))
                self.open_items.append({"type": "card_blocked_temporary", "status": "open", "card_kind": params["kind"], "last4": d["last4"],
                                        "topic_en": f"temporarily blocking your {params['kind']} card ending {d['last4']}",
                                        "topic_hi": f"अपने {w(params['kind'], 'hi')} कार्ड एंडिंग {d['last4']} को टेम्पररी ब्लॉक करवाने"})
                r.texts.append(t("anything_else", lang))
                self.stage, self.offer = "offer", {"kind": "anything_else"}
            r.actions.append({"type": "action_done", "tool": "block_card", "reference": res["reference"]})
        elif d["tool"] == "unblock_card":
            r.texts += [t("unblock_done", lang, kind=w(params["kind"], lang), last4=d["last4"]), t("anything_else", lang)]
            self.open_items.append({"type": "card_unblocked", "status": "closed"})
            ci = self.continuity_item or {}
            if ci.get("type") == "card_blocked_temporary" and ci.get("last4") == d["last4"]:
                self._close_continuity("resolved", "card unblocked")
            self.stage, self.offer = "offer", {"kind": "anything_else"}
        else:
            done = f" {w('and', lang)} ".join(f"{w(k, lang)} {w('enabled_done' if v else 'disabled_done', lang)}" for k, v in params["changes"].items())
            r.texts += [t("controls_done", lang, changes_done=done[:1].upper() + done[1:] if lang != "hi" else done, last4=d["last4"]), t("anything_else", lang)]
            self.stage, self.offer = "offer", {"kind": "anything_else"}
        self.outcomes.append("action_completed")
        self.checked.append(f"{d['tool']} completed")
        return r

    def _exec_controls(self, changes: dict[str, bool], token: str) -> dict[str, Any]:
        # the confirmation was issued over a hashable form of the same parameters
        res = self.policy.execute("set_debit_controls", {"changes": tuple(sorted(changes.items()))}, token)
        return res

    # ------------------------------------------------------------------ clarification / offers
    def _ask_clarify(self, r: Reply, lang: str, kind: str, goal: NLUResult, prompt: str | None) -> None:
        # the same question on back-to-back turns: after asking twice, don't repeat it word for word a third time
        key, turn = (kind, goal.intent), self.stats["turns"]
        last = getattr(self, "_clarify_last", None)
        self._clarify_n = (self._clarify_n + 1) if (last and last[0] == key and turn - last[1] <= 1) else 1
        self._clarify_last = (key, turn)
        if self._clarify_n >= 3:
            self._clarify_n = 0
            self.clarify = None
            r.texts.append(t("clarify_stuck", lang))
            self._offer_transfer(r, "customer_care", "clarification_loop")
            audit.log(self.call_id, "clarification", {"kind": kind, "for_intent": goal.intent, "gave_up": True})
            return
        self.stats["clarifications"] += 1
        self.clarify = {"kind": kind, "goal": goal}
        self.stage = "clarify"
        if prompt:
            r.texts.append(prompt)
        audit.log(self.call_id, "clarification", {"kind": kind, "for_intent": goal.intent})

    def _clarify_extract(self, text: str) -> bool:
        from app.core.nlu_rules import _acct_selector, _block_mode, _card_kind, _channels, _last4, norm
        tt, kind = norm(text), self.clarify["kind"]
        if kind == "account":
            return bool(_acct_selector(tt) or _last4(tt))
        if kind == "card":
            return bool(_card_kind(tt, loose=True) or _last4(tt))
        if kind == "block_mode":
            return bool(_block_mode(tt))
        if kind == "channels":
            return bool(_channels(tt)[0])
        if kind == "channels_dir":
            return _on_off(tt) is not None
        return False

    async def _clarify_answer(self, text: str, nlu: NLUResult, lang: str) -> Reply:
        c = self.clarify
        goal: NLUResult = c["goal"]
        e = dict(goal.entities)
        from app.core.nlu_rules import _acct_selector, _block_mode, _card_kind, _channels, _last4, norm
        tt = norm(text)
        if c["kind"] == "account":
            sel = _acct_selector(tt)
            l4 = _last4(tt)
            if l4:
                e["last4"] = l4
            elif sel:
                e.update(sel)
            elif nlu.entities.get("which") or nlu.entities.get("last4"):
                e.update({k: v for k, v in nlu.entities.items() if k in ("which", "last4", "acct_type")})
            else:
                return self._reask(lang, t("not_understood", lang))
        elif c["kind"] == "card":
            k = _card_kind(tt, loose=True) or nlu.entities.get("card_kind")
            l4 = _last4(tt)
            if l4:
                e["last4"] = l4
            elif k:
                e["card_kind"] = k
            else:
                return self._reask(lang, t("not_understood", lang))
            if _block_mode(tt) and not e.get("block_mode"):
                e["block_mode"] = _block_mode(tt)
        elif c["kind"] == "block_mode":
            m = _block_mode(tt) or nlu.entities.get("block_mode")
            if not m:
                return self._reask(lang, t("which_block_mode", lang))
            e["block_mode"] = m
        elif c["kind"] == "channels_dir":
            ch, _ = _channels(tt)
            if not ch:
                d = _on_off(tt)
                if d is None:
                    named = goal.entities.get("named_channels") or []
                    what = (" और " if lang == "hi" else " and ").join(w(x, lang) for x in named)
                    return self._reask(lang, t("card_controls_on_off", lang, what=what))
                ch = {x: d for x in goal.entities.get("named_channels") or []}
            e["changes"] = ch
            e.pop("named_channels", None)
        elif c["kind"] == "channels":
            ch, uns = _channels(tt)
            if not ch:
                return self._reask(lang, t("card_controls_which", lang))
            e["changes"], e["unsupported"] = ch, uns
        self.clarify, self.stage = None, "normal"
        return await self._run_goal(NLUResult(goal.intent, goal.confidence, e, goal.deferred_intent, goal.deferred_entities), lang)

    def _blocked_status_line(self, lang: str, kind: str, last4: str) -> str:
        """The full status the first time; a short "yes, still blocked" if the caller asks again right away."""
        full = t("already_temp_blocked_offer", lang, kind=w(kind, lang), last4=last4)
        short = t("still_temp_blocked", lang)
        return short if (full in (self.last_reply or "") or short in (self.last_reply or "")) else full

    def _reask(self, lang: str, prompt: str) -> Reply:
        """The caller's reply didn't answer the pending question. Ask once more; the second miss in a row
        stops repeating the question and offers an executive instead."""
        c = self.clarify or {}
        c["misses"] = c.get("misses", 0) + 1
        if c["misses"] >= 2:
            audit.log(self.call_id, "clarification", {"kind": c.get("kind"), "gave_up": True})
            self.clarify, self.stage = None, "normal"
            r = Reply(lang=lang, texts=[t("clarify_stuck", lang)])
            self._offer_transfer(r, "customer_care", "clarification_loop")
            return r
        return Reply(lang=lang, texts=[prompt])

    async def _offer_answer(self, ans: str, lang: str, nlu: NLUResult) -> Reply:
        r = Reply(lang=lang)
        offer = self.offer or {}
        st = self.stage
        self.stage, self.offer = "normal", None
        if st == "continuity_q":
            item = self.continuity_item or {}
            if ans == "no":
                self._close_continuity("dismissed", "caller said it is not about that")
            else:   # same issue: stays open, so the next call can follow up again unless it gets settled now
                audit.log(self.call_id, "continuity", {"answer": "yes", "item_type": item.get("type")})
            if ans == "yes":
                if item.get("type") == "card_blocked_temporary" and _asks_card_status(getattr(self, "_turn_text", "")):
                    return await self._run_goal(NLUResult("debit_card_info" if item.get("card_kind", "debit") == "debit" else "card_block",
                                                          0.8, {"card_kind": item.get("card_kind"), "aspect": "status"}), lang, r)
                if item.get("type") == "card_blocked_temporary":
                    g = NLUResult("card_unblock", 0.8, {"card_kind": item.get("card_kind")})
                    return await self._run_goal(g, lang, r)
                return self._transfer(r, lang, {"card_blocked_permanent": "cards", "dispute": "disputes"}.get(item.get("type"), item.get("dept", "customer_care")),
                                       "follow_up_on_previous_call")
            if self.goal:
                g, self.goal = self.goal, None
                return await self._run_goal(g, lang, r)
            r.texts.append(t("how_help", lang).split("!")[-1].strip())
            return r
        kind = offer.get("kind")
        if kind == "transfer":
            if ans == "yes":
                return self._transfer(r, lang, offer.get("dept", "customer_care"), offer.get("reason", "offered"))
            r.texts.append(t("anything_else", lang))
            self.stage, self.offer = "offer", {"kind": "anything_else"}
            return r
        if kind == "fraud_block":
            if ans == "yes":
                g = NLUResult("card_block", 0.9, {"card_kind": offer.get("card_kind"), "block_mode": "permanent", "reason": "fraud"})
                return await self._run_goal(g, lang, r)
            r.texts.append(t("dispute_route", lang))
            return self._transfer(r, lang, "disputes", "dispute", say=False)
        if kind == "deferred":
            if ans == "yes":
                return await self._run_goal(offer["goal"], lang, r)
            r.texts.append(t("anything_else", lang))
            self.stage, self.offer = "offer", {"kind": "anything_else"}
            return r
        if kind == "retry_or_transfer":
            if ans == "yes" and offer.get("goal"):
                return await self._run_goal(offer["goal"], lang, r)
            return self._transfer(r, lang, offer.get("dept", "customer_care"), "backend_unavailable")
        if kind == "more_info":
            if ans == "yes":
                r.texts += [offer["text"], t("anything_else", lang)]
            else:
                r.texts.append(t("anything_else", lang))
            self.stage, self.offer = "offer", {"kind": "anything_else"}
            return r
        if kind == "anything_else":
            if ans == "no":
                return self._close(r, lang)
            r.texts.append(t("how_help", lang).split("!")[-1].strip())
            return r
        r.texts.append(t("anything_else", lang))
        return r

    # ------------------------------------------------------------------ KB
    @staticmethod
    def _public_or_personal(nlu: NLUResult, text: str) -> NLUResult:
        """Questions that sound personal but are about a product in general go to the KB:
        'annual charges of the Zenith Plus credit card' (a card the caller may not hold),
        'balance to maintain for higher returns in my savings account' (an interest-slab question)."""
        n = norm(text)
        a = nlu.entities.get("aspect")
        if nlu.intent == "cc_info" and a == "fee":
            prod = kb.snap_product(text)
            if prod and prod not in kb.SAVINGS_VARIANTS and not re.search(r"\bmy\b|मेरे|मेरा|मेरी|\bmera\b|\bmeri\b", n):
                return NLUResult("kb_question", nlu.confidence, {}, source=nlu.source, kb_query=text)
        if nlu.intent == "account_info" and a == "min_balance" and re.search(r"return|interest|ब्याज|\brate\b|रिटर्न|इंटरेस्ट", n):
            return NLUResult("kb_question", nlu.confidence, {}, source=nlu.source, kb_query=text)
        # "What is the FD rate for senior citizens for 3 years?" is about the bank's rates, not the caller's
        # deposit: answer from the rates sheet, never ask for verification
        if nlu.intent in ("fd_info", "account_info", "loan_info") and re.search(RATE_WORDS, n) and not re.search(OWN_WORDS, n):
            return NLUResult("kb_question", nlu.confidence, {}, source=nlu.source, kb_query=text)
        # "Tell me about the gold loan" names a loan product without asking about the caller's own loan
        if nlu.intent == "loan_info" and re.search(r"\b(gold|home|personal|car|vehicle|business|micro|two wheeler)\s+loan|गोल्ड लोन|होम लोन|पर्सनल लोन", n) \
                and not re.search(OWN_WORDS, n) and not re.search(
                    r"\bemi\b|ईएमआई|outstanding|baaki|baki|बाकी|बकाया|\bdue\b|ड्यू|paid|tenure left|kitni (emi|kisht)|closure|foreclos", n):
            return NLUResult("kb_question", nlu.confidence, {}, source=nlu.source, kb_query=text)
        return nlu

    def _rate_followup(self, text: str, nlu: NLUResult) -> str | None:
        """'and for 5 years?' / 'what about normal customers?' / 'aur 2 saal ka?' right after a rates answer:
        the previous question with only the changed detail (tenure, senior or not) swapped in."""
        prev = self.ctx.get("last_kb_question")
        if not prev or self.ctx.get("last_topic") != "kb" or nlu.intent not in ("unknown", "kb_question", "fd_info", "account_info", "loan_info", "selection"):
            return None
        n = norm(text)
        if len(n.split()) > 9 or re.search(OWN_WORDS, n) or kb.snap_product(text) or not re.search(RATE_WORDS, norm(prev)):
            return None
        tenure = kb.TENURE_RE.search(n)
        senior = re.search(r"senior|सीनियर|60\+|retired|बुजुर्ग", n)
        regular = re.search(r"normal|regular|general|non.?senior|सामान्य|नॉर्मल|रेगुलर|आम|others?\b|everyone", n)
        if not (tenure or senior or regular):
            return None
        q = prev
        if tenure:
            q = re.sub(r"\b(for|of|के लिए)\s*(?=[?।]|$)", "", kb.TENURE_RE.sub("", q).strip()).strip(" ?") + f" for {tenure.group(0)}"
        if senior or regular:
            q = re.sub(r"(for |के लिए )?(senior citizens?|सीनियर सिटीज़न|सीनियर सिटिजन|senior)( के लिए)?", "", q, flags=re.I)
            if senior:
                q += " for senior citizens"
        return re.sub(r"\s+", " ", q).strip()

    @staticmethod
    def _own_card_fee_question(text: str) -> bool:
        """'What are the credit card annual charges?' with no card named: the caller means their own card."""
        n = norm(text)
        if not re.search(r"credit card|क्रेडिट कार्ड|card|कार्ड", n) or not re.search(r"fee|फीस|फ़ीस|charge|चार्ज|annual|एनुअल|joining", n):
            return False
        prod = kb.snap_product(text)
        return prod is None or prod in kb.SAVINGS_VARIANTS

    def _with_kb_context(self, text: str) -> str:
        """Short follow-ups ("and how much interest will I get?") inherit the previous KB question's product."""
        prev = self.ctx.get("last_kb_question")
        n = norm(text)
        topic_words = r"saving|सेविंग|account|अकाउंट|\bfd\b|एफडी|fixed|deposit|loan|लोन|card|कार्ड|insurance|बीमा|mutual|fund"
        # only a real follow-up inherits ("and how much interest?", "what about 2 years?", "is it taxable?"); a new
        # full question about something unknown ("documents for a personal drone?") must not become the last topic's
        follow_up = re.match(r"(and|aur|also|what about|how about|toh|to|phir|उसका|उस|इसका|इस|और)\b", n) or \
            re.search(r"\b(it|its|that|this|those|उसका|उसकी|उसमें|इसका|इसमें|वो|वह)\b", n) or len(n.split()) <= 4
        if prev and follow_up and len(n.split()) <= 9 and not kb.snap_product(text) and not re.search(topic_words, n):
            return prev + " " + text
        return text

    async def _kb(self, text: str, nlu: NLUResult, lang: str, r: Reply, keep_stage: bool = False) -> Reply:
        own = {}
        if self.policy.auth.level >= 2:
            try:
                cc = (await self._call("get_credit_card"))["cards"]
                own["cc_variant"] = cc[0]["variant"] if cc else None
            except Exception:  # noqa: BLE001
                pass
        ans = await kb.answer(self.llm, text, nlu.kb_query, lang, own)
        audit.log(self.call_id, "kb_answer", {"question": text, "method": ans.method, "sources": ans.sources, "grounded": ans.grounded,
                                              **{k: v for k, v in ans.detail.items() if k != "more_text"}})
        r.texts.append(ans.text)
        self.ctx["last_topic"] = "kb"
        if ans.method != "not_found":
            self.ctx["last_kb_question"] = text
        if ans.detail.get("more_text") and not keep_stage:
            # progressive disclosure: short answer first, the rest only if the caller wants it
            self.outcomes.append("answered")
            self.stage, self.offer = "offer", {"kind": "more_info", "text": ans.detail["more_text"]}
            return r
        if ans.method == "not_found":
            self.unresolved = "kb_not_found"
            if not keep_stage:
                self.stage, self.offer = "offer", {"kind": "transfer", "dept": ans.detail.get("offer_transfer", "customer_care"), "reason": "kb_not_found"}
        else:
            self.outcomes.append("answered")
        if keep_stage:
            prompt = {"auth_mobile": "auth_ask_mobile", "auth_last4": "auth_ask_last4", "auth_otp": "otp_sent"}.get(self.stage)
            if prompt:
                r.texts.append(t(prompt, lang))
        return r

    # ------------------------------------------------------------------ transfer / close
    def _dept_for_context(self) -> str:
        return TOPIC_DEPT.get(self.ctx.get("last_topic", ""), "customer_care")

    def handoff_context(self, reason: str) -> dict[str, Any]:
        a = self.policy.auth
        name = bank.first_name(a.cif) if a.cif else None
        mem = audit.recent_memory(a.cif, 3) if a.cif else []
        return {
            "call_id": self.call_id, "reason": reason, "language": self.lang.reply_lang, "languages_seen": sorted(self.langs_seen),
            "verified": a.level >= 2, "auth_level": a.level, "customer_first_name": name,
            "customer_ref": (a.cif[-4:] if a.cif else None),
            "intents": self.intents, "checked": self.checked[-8:], "outcomes": self.outcomes[-6:],
            "open_issue": self.unresolved, "open_items": self.open_items,
            "frustration": "frustration" in self.intents,
            "recent_transcript": self.history[-10:],
            "previous_calls": [{"date": m["created_at"][:10], "summary": m["summary"], "outcome": m["outcome"]} for m in mem],
        }

    def _transfer(self, r: Reply, lang: str, dept_key: str, reason: str, say: bool = True) -> Reply:
        ctx = self.handoff_context(reason)
        hid = audit.create_handoff(self.call_id, dept_key, reason, ctx)
        audit.log(self.call_id, "escalation", {"department": dept_key, "reason": reason, "handoff_id": hid})
        audit.update_call(self.call_id, escalated=1, department=dept_key, escalation_reason=reason)
        if say:
            r.texts.append(t("transfer", lang, dept=dept(dept_key, lang)))
        self.stage, self.offer = "transferred", {"dept": dept_key}
        self.transferred = True
        self.outcomes.append("transferred")
        if reason not in ("customer_request",) and not self.unresolved:
            self.unresolved = reason
        self.open_items.append({"type": "escalated", "status": "open", "dept": dept_key, "reason": reason,
                                "topic_en": f"an issue we passed to our {dept(dept_key, 'en')} team",
                                "topic_hi": f"एक मामले के बारे में, जो हमने {dept(dept_key, 'hi')} टीम को भेजा था"})
        r.actions.append({"type": "transfer", "handoff_id": hid, "department": dept_key, "context": ctx})
        return r

    def _close(self, r: Reply, lang: str, text: str = "") -> Reply:
        score = _rating(text, in_csat=False) if text else None
        if score and not self.csat_asked:
            # "nothing more, I'm giving you a rating of 5": the rating came with the goodbye, so don't ask for it
            self.csat_asked = True
            audit.update_call(self.call_id, csat=int(score))
            audit.log(self.call_id, "csat", {"score": int(score), "given_with": "goodbye"})
            r.texts.append(t("csat_thanks", lang))
        if not self.csat_asked:
            self.csat_asked = True
            self.stage = "csat"
            r.texts.append(t("csat_ask", lang))
            r.expect = "csat"
            return r
        r.texts.append(t("goodbye", lang, bank=settings.bank_name))
        r.end_call = True
        return r

    def _csat_retry(self, lang: str) -> Reply:
        """The rating wasn't caught: ask once more (keypad suggested), then say goodbye without one."""
        r = Reply(lang=lang)
        if getattr(self, "csat_retried", False):
            r.texts.append(t("goodbye", lang, bank=settings.bank_name))
            r.end_call = True
            self.stage = "ended"
            return r
        self.csat_retried = True
        self.stage = "csat"
        r.texts.append(t("csat_retry", lang))
        r.expect = "csat"
        return r

    def _csat_turn(self, text: str, dtmf: str | None, lang: str) -> Reply:
        r = Reply(lang=lang)
        d = (dtmf or "")[:1] or _rating(text or "", in_csat=True) or ""
        if d and d in "12345":
            audit.update_call(self.call_id, csat=int(d))
            audit.log(self.call_id, "csat", {"score": int(d)})
            r.texts.append(t("csat_thanks", lang))
        elif text and not _closing(text) and not getattr(self, "csat_retried", False):
            return self._csat_retry(lang)
        r.texts.append(t("goodbye", lang, bank=settings.bank_name))
        r.end_call = True
        self.stage = "ended"
        return r

    # ------------------------------------------------------------------ bookkeeping
    def _nlu_ctx(self) -> dict[str, Any]:
        return {"last_topic": self.ctx.get("last_topic"), "last_intent": self.ctx.get("last_intent"),
                "pending": self.clarify["kind"] if self.clarify else (self.offer or {}).get("kind"), "last_agent_said": self.last_reply[-300:]}

    def _remember_agent(self, r: Reply) -> None:
        if r.text:
            self.last_reply = r.text
            self.history.append({"role": "agent", "text": r.text})

    def finalize(self) -> None:
        if self.ended:
            return
        self.ended = True
        tm = sorted(self.stats["turn_ms"])
        resolved = bool(self.outcomes) and not self.unresolved and "auth_failed" not in self.outcomes
        outcome = "transferred" if self.transferred else ("resolved" if resolved else "unresolved" if self.unresolved else "no_request")
        summary = self._summary(outcome)
        audit.update_call(
            self.call_id, ended_at=__import__("datetime").datetime.now().isoformat(timespec="milliseconds"),
            languages=sorted(self.langs_seen), lang_switches=self.lang.switches, intents=self.intents, outcome=outcome,
            resolved=int(resolved), turns=self.stats["turns"], nlu_fallbacks=self.stats["nlu_fallbacks"],
            clarifications=self.stats["clarifications"], errors=self.stats["errors"],
            avg_turn_ms=int(sum(tm) / len(tm)) if tm else None, p95_turn_ms=tm[int(0.95 * (len(tm) - 1))] if tm else None,
            first_response_ms=self.stats["first_response_ms"], summary=summary, unresolved_need=self.unresolved,
        )
        audit.log(self.call_id, "call_ended", {"outcome": outcome, "summary": summary})
        if self.policy.auth.cif:
            items = [i for i in self.open_items if i.get("status") == "open"]
            audit.save_memory(self.policy.auth.cif, self.call_id, summary, items, outcome, self.lang.reply_lang)

    def _summary(self, outcome: str) -> str:
        parts = []
        if self.intents:
            parts.append("Asked about: " + ", ".join(dict.fromkeys(self.intents)))
        if self.checked:
            parts.append("Checked: " + "; ".join(self.checked[-5:]))
        if self.unresolved:
            parts.append("Open need: " + self.unresolved)
        parts.append("Outcome: " + outcome)
        return ". ".join(parts)


# ---- call rating (CSAT) ----------------------------------------------------------------------
_RATING_WORDS = (("5", r"\b(five|paanch|panch)\b|पाँच|पांच"), ("4", r"\b(four|chaar|char)\b|चार"),
                 ("3", r"\b(three|teen)\b|तीन"), ("2", r"\b(two)\b|दो"), ("1", r"\b(one|ek)\b|एक"))
# what Whisper writes for a spoken "four" / "two" when it has no context: only trusted as a rating in the rating step
_RATING_SOUNDALIKE = (("4", r"\b(for|fore|far|får|fourth)\b"), ("2", r"\b(to|too)\b"),
                      ("5", r"\b(pa+n?ch\w*|pa+ts?|p[aá]tio|punch|पंच|पच)\b"))   # "पाँच" as Whisper writes it in English
_RATING_CTX = re.compile(r"\b(rating|rate|rated|give|giving|gave|score|out of|stars?)\b|रेटिंग|नंबर|दूंगा|दूँगा|दूंगी|दूँगी|देता|देती|दे रह", re.I)


def _rating(text: str, in_csat: bool) -> str | None:
    """A 1-5 rating in what the caller said, or None. In the rating step a short answer is enough
    ("four", "5", "for, I'll give you a for"); anywhere else it needs rating words ("I'm giving you a rating of 5")."""
    s = norm(text)
    if not s:
        return None
    ctx = bool(_RATING_CTX.search(s))
    # without rating words, only a bare answer counts: "four", "5", "for, for" (not "ek minute", "talk to agent")
    bare = {"a", "an", "it", "is", "maybe", "um", "uhh", "hmm", "ok", "okay", "and", "out", "of", "ji", "जी", "मैं"}
    nums = {"1", "2", "3", "4", "5", "one", "two", "three", "four", "five", "ek", "teen", "chaar", "char", "paanch", "panch",
            "for", "fore", "far", "får", "to", "too", "एक", "दो", "तीन", "चार", "पाँच", "पांच"}
    toks = re.findall(r"[\wåáऀ-ॿ]+", s)
    sound = [pat for _, pat in _RATING_SOUNDALIKE]
    short = bool(toks) and len(toks) <= 4 and all(w in nums or w in bare or any(re.fullmatch(p.replace("\\b", ""), w) for p in sound) for w in toks)
    if not (ctx or in_csat):
        return None
    if ctx or short:   # the first number said wins: "four out of five" is 4
        found = [(m.start(), m.group(1)) for m in re.finditer(r"(?<!\d)([1-5])(?!\d)", s)]
        found += [(m.start(), val) for val, pat in _RATING_WORDS for m in re.finditer(pat, s)]
        if found:
            return min(found)[1]
    if in_csat:
        for val, pat in _RATING_SOUNDALIKE:
            if re.search(pat, s) and (ctx or short) and not re.search(r"\b(card|account|loan|balance|block|transfer)\b", s):
                return val
    return None


CSAT_EXIT = PERSONAL | {"kb_question", "card_block", "card_unblock", "card_controls"}


def _closing(text: str, intent: str | None = None) -> bool:
    """A goodbye / thanks / "no" (as opposed to unclear speech)."""
    return intent in ("thanks", "goodbye", "no", "yes", "cancel") or bool(re.search(
        r"\b(bye|thank|thanks|that'?s all|nothing|no|nahi|nahin|bas)\b|धन्यवाद|शुक्रिया|बस|नहीं|نہیں|شکریہ", norm(text)))


def _only_language_request(text: str) -> bool:
    """True when the sentence is just "please speak / tell me in Hindi" (nothing else asked)."""
    from app.core.language import LANG_REQUEST_EN, LANG_REQUEST_HI
    rest = LANG_REQUEST_EN.sub(" ", LANG_REQUEST_HI.sub(" ", text or ""))
    filler = {"please", "plz", "can", "you", "could", "speak", "talk", "tell", "me", "explain", "say", "it", "that", "again", "in",
              "bataiye", "bataiyе", "batao", "bolo", "boliye", "dijiye", "jaankari", "jankari", "baat", "kariye", "karo", "me", "mein",
              "बताइए", "बताईए", "बताओ", "बोलिए", "बोलो", "दीजिए", "दीजिये", "जानकारी", "बात", "कीजिए", "करिए", "करो", "में", "मुझे",
              "प्लीज़", "प्लीज", "ज़रा", "जरा", "और", "भी", "ji", "जी", "ok", "okay"}
    words = [w for w in re.findall(r"[\w\u0900-\u097f]+", rest.lower())]
    return len([w for w in words if w not in filler]) == 0


def _on_off(tt: str) -> bool | None:
    """"off" -> False, "on" -> True, unclear -> None (for "should I turn it off or on?")."""
    from app.core.nlu_rules import DISABLE_W, ENABLE_W
    off = bool(re.search(DISABLE_W, tt)) or bool(re.search(r"\b(off|band|bandh)\b|बंद|बन्द|रोक", tt))
    on = bool(re.search(ENABLE_W, tt)) or bool(re.search(r"\b(on|chalu|chaalu)\b|चालू|खोल", tt))
    return None if off == on else (not off)


CARD_STATUS_Q = re.compile(r"\bstatus\b|already blocked|is (it|my card|the card) (still )?blocked|blocked (right|na|hai|ho gaya)|"
                           r"isn'?t it (already )?blocked|kya (yeh |ye |mera card )?block|स्टेटस|स्थिति|ब्लॉक (है|हो गया|हुआ)|ब्लॉक है क्या")


def _asks_card_status(text: str) -> bool:
    """"What's the status?" / "is it already blocked?": a question about the card, not a block request."""
    tt = norm(text or "")
    if re.search(r"unblock|अनब्लॉक|un-block|chalu|चालू", tt):
        return False
    return bool(CARD_STATUS_Q.search(tt) or re.search(r"\b(is|isn'?t|was)\b.{0,25}\bblocked\b|blocked\b.{0,10}\b(right|na|kya)\b", tt))
