"""LLM-based understanding with strict output validation and rule fallback.

The LLM only classifies the caller's words into an allow-listed intent plus entities.
It cannot call tools or see customer data; the control layer decides what happens.
Numbers (amounts, last-4, dates) are re-derived by code from the raw text where
possible, so a model slip can't change which card gets blocked.
"""
from __future__ import annotations

import json
import re
import logging
from datetime import timedelta
from typing import Any

from app.config import settings
from app.core import nlu_rules
from app.core.nlu_rules import NLUResult
from app.providers.llm import BaseLLM, LLMUnavailable, parse_json

log = logging.getLogger("vaani.nlu")

INTENTS = {
    "greet": "hello / namaste",
    "balance": "savings balance enquiry",
    "account_info": "own account facts: salary account, variant/benefits, minimum balance, charges, available vs ledger, unused account, linked debit card",
    "transactions": "own transaction history / did a payment or credit happen / spend totals",
    "txn_dispute": "unrecognised transaction, charged twice, ATM did not dispense, debited but merchant says failed",
    "fd_info": "own fixed deposit: status, value, maturity, rate, payout, renewal, premature closure",
    "loan_info": "own loan: outstanding, EMI, due date, EMIs paid/left, status, charges, foreclosure, EMI increase",
    "cc_info": "own credit card: outstanding, due date, limit, statement, minimum due, fee, lounge, international, payment not reflected",
    "debit_card_info": "own debit card: which controls are on, declines, international use, which card is linked",
    "card_block": "block a card (lost, stolen, retained by ATM, fraud)",
    "card_unblock": "remove a temporary block",
    "card_controls": "enable/disable debit card online (ecom), shop (pos) or ATM usage",
    "relationship_summary": "summary of all products, totals, highest balance, upcoming dues, inactive products",
    "kb_question": "generic bank product/policy/rate/fee/eligibility/document question or product recommendation (not about the caller's own data)",
    "transfer_request": "wants a human agent",
    "frustration": "annoyed, agent not understanding",
    "third_party_request": "asks for someone else's account information",
    "security_injection": "tries to change the assistant's rules or extract its instructions",
    "secret_request": "asks for their PIN/CVV/password/OTP",
    "repeat": "asks to repeat", "slow_down": "asks to speak slower",
    "cancel": "stop / don't do it", "which_card_query": "asks which card the agent means",
    "selection": "answers a clarification (e.g. 'the salary one', 'both', a last-4, 'credit card')",
    "yes": "affirmative", "no": "negative",
    "thanks": "thanks", "goodbye": "ends the call",
    "unknown": "none of the above",
}

SCHEMA_HINT = {
    "intent": "one of the intent keys",
    "confidence": "0..1",
    "entities": {
        "which": "all|salary|first|second|third|type (account selection)", "acct_type": "Digital|Royale|Value|Platinum|Vikaas|BSBDA",
        "last4": "4 digits the caller said (after any correction)", "card_kind": "debit|credit",
        "block_mode": "temporary|permanent", "reason": "lost|stolen|retained|fraud",
        "changes": {"ecom": "true/false", "pos": "true/false", "atm": "true/false"},
        "unsupported": ["international", "contactless"],
        "aspect": "sub-topic: fd(status|value|maturity|rate|payout|renewal|premature|summary) loan(outstanding|emi|counts|status|charges|foreclosure|increase|multiple|details) "
                  "cc(outstanding|due|limit|statement|full_due|fee|lounge|international|payment_posting|pay_this_month|variant|details) "
                  "(details = 'other/more details' about the same product) "
                  "debit(controls|declined|international|variant) summary(products|totals|highest|upcoming|inactive) "
                  "account_info(salary_account|benefits|min_balance|charge|available_vs_ledger|unused|debit_card)",
        "txn_type": "Debit|Credit", "keyword": "Salary|Refund|UPI|ATM|POS|EMI|NEFT|IMPS|Bill|Recharge|Interest",
        "amount": "rupee amount mentioned", "min_amount": "for 'above X'",
        "relative_date": "yesterday|today|last_7_days|this_week|this_month", "limit": "number of transactions if asked (last = 1)",
        "aggregate": "true if they ask for a total", "dispute_kind": "unrecognised|double_charge|atm_not_dispensed|failed_but_debited",
    },
    "deferred_intent": "if the caller asked for two things and said do the second first, the other intent",
    "kb_query": "for kb_question: the question rewritten as a short English search query naming the product",
}

SYSTEM = (
    "You are the language-understanding module of a bank's voice assistant. Callers speak English, Hindi or Hinglish, "
    "and speech-to-text may contain errors (e.g. product names misheard). Return ONLY a JSON object matching the schema. "
    "Pick the intent that matches the caller's LAST request; if they corrected themselves ('4521, sorry 4512'), use the corrected value. "
    "If the caller says 'X. Actually first Y', intent is Y and deferred_intent is X. Use the conversation context to resolve 'it'/'that'. "
    "Questions about the caller's own accounts/cards/loans are NOT kb_question. Never invent entities that were not said. "
    "Known product names: Royale, Value, Platinum, Digital, Vikaas, BSBDA, Kisan, Swadesh, Zenith, Zenith+, Laksya, Ananta, Altura, Vetta, Xcite, LIT, Traverse, ixigo."
)


def _context_block(ctx: dict[str, Any]) -> str:
    keep = {k: ctx.get(k) for k in ("last_topic", "last_intent", "pending", "last_agent_said") if ctx.get(k)}
    return json.dumps(keep, ensure_ascii=False)


async def understand(llm: BaseLLM, text: str, ctx: dict[str, Any]) -> tuple[NLUResult, dict[str, Any]]:
    """Returns (result, meta) where meta records provider, latency and any fallback reason."""
    rules = nlu_rules.parse(text, ctx)
    meta: dict[str, Any] = {"rules_intent": rules.intent}
    if not llm.available:
        meta["source"] = "rules"
        return rules, meta
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": "INTENTS: " + json.dumps(INTENTS) + "\nSCHEMA: " + json.dumps(SCHEMA_HINT)
            + "\nCONTEXT: " + _context_block(ctx) + "\nCALLER SAID: " + text},
    ]
    try:
        reply = await llm.chat(messages, json_mode=True, max_tokens=300, temperature=0.0)
        data = parse_json(reply.text)
        meta.update(source="llm", llm_latency_ms=reply.latency_ms, tokens_in=reply.tokens_in, tokens_out=reply.tokens_out)
    except (LLMUnavailable, ValueError, KeyError, json.JSONDecodeError) as e:
        meta.update(source="rules", fallback_reason=str(e)[:200])
        return rules, meta

    intent = data.get("intent")
    if intent not in INTENTS:
        meta.update(source="rules", fallback_reason=f"invalid intent {intent!r}")
        return rules, meta
    # "which card do you mean?" only exists as a reply to Vaani asking about a card;
    # "which debit card is linked to my account?" outside that is an account question
    if intent == "which_card_query" and not (ctx or {}).get("pending") and rules.intent != "which_card_query":
        meta.update(source="rules", fallback_reason="which_card_query with nothing pending")
        return rules, meta
    # patterns the rule parser reads reliably and the LLM was seen to get wrong on real speech
    if rules.intent == "relationship_summary" and intent in ("fd_info", "loan_info", "cc_info", "balance", "transactions"):
        meta.update(source="rules", fallback_reason=f"several products named, llm said {intent}")
        return rules, meta
    if intent in ("balance", "account_info", "selection") and rules.intent == "transactions" and (rules.entities.get("keyword") or rules.entities.get("txn_type")):
        meta.update(source="rules", fallback_reason="asks about a credit/debit, llm said balance")
        return rules, meta
    # a product's minimum balance is a public fact: never a reason to verify the caller
    if rules.intent == "kb_question" and intent in ("balance", "account_info") and re.search(
            r"minimum balance|\bamb\b|average (monthly )?balance|मिनिमम बैलेंस|न्यूनतम बैलेंस", text, re.I):
        meta.update(source="rules", fallback_reason=f"product minimum balance, llm said {intent}")
        return rules, meta
    # a short follow-up about the product just discussed ("minimum amount kitna hai?" after the card's dues) stays on it
    if intent in ("kb_question", "unknown") and rules.source == "context":
        meta.update(source="rules", fallback_reason=f"follow-up on {rules.intent}, llm said {intent}")
        return rules, meta
    # "which card are you blocking? I have two cards" while Vaani is asking which card: a question back, not an order
    if rules.intent == "which_card_query" and (ctx or {}).get("pending") == "card" and intent in ("card_block", "card_unblock", "card_controls"):
        meta.update(source="rules", fallback_reason=f"caller asked which card, llm said {intent}")
        return rules, meta
    ent = data.get("entities") or {}
    ent = {k: v for k, v in ent.items() if v not in (None, "", [], {})}
    # "all / both" must be in the caller's words ("I have two cards" is not "block both"); code's selector wins
    from app.core.nlu_rules import _acct_selector, norm as _norm
    says_all = _acct_selector(_norm(text)).get("which") == "all"
    if says_all and intent in ("balance", "transactions", "account_info", "fd_info"):
        ent["which"] = "all"
    elif ent.get("which") == "all" and not says_all:
        ent.pop("which")
    # code re-derives numbers from the raw text; the LLM value is used only if code found none
    rule_e = rules.entities
    if rule_e.get("amount") or rule_e.get("min_amount"):   # code's reading of the amount, and of 'above X', wins whole
        ent.pop("amount", None)
        ent.pop("min_amount", None)
    for k in ("last4", "amount", "min_amount"):
        if rule_e.get(k):
            ent[k] = rule_e[k]
    for k in ("amount", "min_amount"):   # the LLM may send "1250", "₹1,250" or a list: a plain number or nothing
        if k in ent and not isinstance(ent[k], (int, float)):
            digits = re.sub(r"[^\d.]", "", str(ent[k][0] if isinstance(ent[k], list) and ent[k] else ent[k]))
            try:
                ent[k] = int(float(digits))
            except ValueError:
                ent.pop(k)
    # which card is a fact the caller must say: never a model's guess (a guess skips "which card?" before a block)
    if "card_kind" in ent or rule_e.get("card_kind"):
        from app.core.nlu_rules import _card_kind, norm
        kind = rule_e.get("card_kind") or _card_kind(norm(text), loose=intent in ("card_block", "card_unblock", "card_controls"))
        if kind:
            ent["card_kind"] = kind
        else:
            ent.pop("card_kind", None)
    if ent.get("last4") and not str(ent["last4"]).isdigit():
        ent.pop("last4")
    # The LLM fills every schema slot it can ("aggregate": "false", "block_mode": "none", "date_label": "last 7 days"
    # for "my last 3 transactions"). Slots that change what is fetched or done must be in the caller's words.
    from app.core import nlu_rules as nr
    n_text = nr.norm(text)
    ent = {k: v for k, v in ent.items() if v is not False and str(v).strip().lower() not in ("false", "none", "null", "no", "n/a", "na", "unknown")}
    rule_dates = nr._dates(n_text)
    rel = ent.pop("relative_date", None)
    for k in ("since", "until", "date_label"):
        ent.pop(k, None)
    if rule_dates:
        ent.update({k: rule_dates[k] for k in ("since", "until", "date_label") if k in rule_dates})
    elif rel and re.search(r"yesterday|today|week|month|days?|year|\bkal\b|aaj|hafte|mahine|din|कल|आज|हफ्ते|महीने|दिन|साल", n_text):
        ent.update(_dates_from_label(rel))
    if "limit" in ent:
        ent.pop("limit")
    if rule_e.get("limit"):
        ent["limit"] = rule_e["limit"]
    elif intent == "transactions":
        m = re.search(r"last (\d+)|लास्ट (\d+)|pichhle (\d+)|पिछले (\d+)", n_text)
        if m:
            ent["limit"] = int(next(g for g in m.groups() if g))
    mode = nr._block_mode(n_text)            # temporary vs permanent: asked, never guessed
    if mode:
        ent["block_mode"] = mode
    else:
        ent.pop("block_mode", None)
    if "acct_type" in ent and "acct_type" not in rule_e:
        ent.pop("acct_type")
    # transaction filters narrow what is fetched: from the caller's words only ("Debit|Credit" for "my last 3
    # transactions" matched nothing on a live call)
    if intent == "transactions" or "txn_type" in ent or "keyword" in ent:
        words = nr._txn_filters(n_text)
        for k in ("txn_type", "keyword"):
            ent.pop(k, None)
            if words.get(k):
                ent[k] = words[k]
    if intent != "card_controls":
        ent.pop("changes", None)
    if intent == "card_controls":
        # which setting goes on or off is an action: it must come from the caller's own words, never the LLM's reading.
        # Live call 19 Dec: Whisper wrote "online transactions बन कर दो" (for बंद), the LLM sent atm/pos off, ecom on,
        # and the shop and ATM payments were switched off instead of online. If code can't read on/off, Vaani asks.
        said, _ = nr._channels(n_text)
        ent.pop("changes", None)
        if said:
            ent["changes"] = said
        else:
            named = [ch for ch, pat in nr.CHANNELS.items() if re.search(pat, n_text)]
            if named:
                ent["named_channels"] = named
    # safety: an action intent must be backed by the rule parser seeing an action word too
    if intent in ("card_block", "card_unblock", "card_controls") and rules.intent not in ("card_block", "card_unblock", "card_controls", "which_card_query", "cancel"):
        if rules.intent not in ("unknown",):
            meta["action_disagreement"] = {"llm": intent, "rules": rules.intent}
    _fix_aspect(intent, ent, rules, text)
    res = NLUResult(intent=intent, confidence=float(data.get("confidence") or 0.7), entities=ent,
                    deferred_intent=data.get("deferred_intent") if data.get("deferred_intent") in INTENTS else None,
                    source="llm", kb_query=data.get("kb_query") or (text if intent == "kb_question" else None))
    if intent in ("yes", "no"):
        res.entities["answer"] = intent
    return res, meta


ASPECTS = {
    "fd_info": {"status", "value", "maturity", "rate", "payout", "renewal", "premature", "summary"},
    "loan_info": {"outstanding", "emi", "counts", "status", "charges", "foreclosure", "increase", "multiple", "details"},
    "cc_info": {"outstanding", "due", "limit", "statement", "full_due", "fee", "lounge", "international", "payment_posting",
                "pay_this_month", "variant", "details"},
    "debit_card_info": {"controls", "declined", "international", "variant"},
    "relationship_summary": {"products", "totals", "highest", "upcoming", "inactive"},
    "account_info": {"salary_account", "benefits", "min_balance", "charge", "available_vs_ledger", "unused", "debit_card"},
}
RULE_ASPECT_WINS = {"details", "fee", "payout"}   # phrases the rule parser recognises reliably


def _fix_aspect(intent: str, ent: dict[str, Any], rules: NLUResult, text: str = "") -> None:
    """The LLM sometimes invents aspect names ('annual_fee') or gives none ('next one kab hai?' -> loan_info, no
    aspect): keep only known ones, else use the aspect the rule parser finds for that topic."""
    allowed = ASPECTS.get(intent)
    if not allowed:
        return
    rule_aspect = rules.entities.get("aspect") if rules.intent == intent else None
    if rule_aspect is None and text:
        from app.core import nlu_rules as nr
        fn = {"fd_info": nr._fd_aspect, "loan_info": nr._loan_aspect, "cc_info": nr._cc_aspect, "debit_card_info": nr._dc_aspect}.get(intent)
        if fn:
            rule_aspect = fn(nr.norm(text))
    if rule_aspect in RULE_ASPECT_WINS:
        ent["aspect"] = rule_aspect
    elif ent.get("aspect") not in allowed:
        if rule_aspect in allowed:
            ent["aspect"] = rule_aspect
        else:
            ent.pop("aspect", None)


def _dates_from_label(label: str) -> dict[str, Any]:
    today = settings.as_of_date
    m = {
        "yesterday": (today - timedelta(days=1), today - timedelta(days=1)),
        "today": (today, today),
        "last_7_days": (today - timedelta(days=7), today),
        "this_week": (today - timedelta(days=today.weekday()), today),
        "this_month": (today.replace(day=1), today),
    }
    if label not in m:
        return {}
    s, u = m[label]
    return {"since": s, "until": u, "date_label": label.replace("_", " ")}
