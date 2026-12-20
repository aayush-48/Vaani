"""Deterministic understanding for English, Hindi (Devanagari) and romanised Hinglish.

Two roles:
1. Always-on parsers for constrained inputs (yes/no, digits, names, OTP) used by the
   control layer: these never go through the LLM.
2. A complete fallback intent/entity extractor, so the agent still works (and the
   benchmark still runs) when no LLM is configured or the LLM times out.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from app.config import settings

# ---------------------------------------------------------------------------
# normalisation
# ---------------------------------------------------------------------------

def norm(text: str) -> str:
    t = (text or "").replace("\u093c", "").replace("\u0901", "\u0902").replace("’", "'").replace("‘", "'")
    t = re.sub(r"(?<=[a-zA-Z])-(?=[a-zA-Z])", " ", t)   # minimum-balance -> minimum balance
    return re.sub(r"\s+", " ", t).strip().lower()


def npat(p: str) -> str:
    """Normalise a regex pattern the same way as text (nukta / chandrabindu)."""
    return p.replace("\u093c", "").replace("\u0901", "\u0902")


DIGIT_WORDS = {
    "zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2", "to": None, "three": "3", "four": "4", "for": None,
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "shunya": "0", "ek": "1", "do": None, "teen": "3", "char": "4", "chaar": "4", "paanch": "5", "panch": "5",
    "chhe": "6", "chhah": "6", "che": "6", "saat": "7", "aath": "8", "nau": "9",
    "शून्य": "0", "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पांच": "5", "पाच": "5", "छह": "6", "छः": "6", "छे": "6",
    "सात": "7", "आठ": "8", "नौ": "9", "जीरो": "0", "ज़ीरो": "0",
}
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def spoken_digits_to_text(text: str) -> str:
    """'seven three five five' -> '7355'; 'double five' -> '55'. A single number word ("two cards",
    "दो बार") is left alone: only runs of two or more digit words are treated as a spoken number."""
    text = text.translate(DEVANAGARI_DIGITS)
    toks = re.findall(r"\S+", text)
    out: list[str] = []
    run: list[tuple[str, str]] = []   # (original token, digits)

    def flush():
        if len(run) >= 2 or (len(run) == 1 and len(run[0][1]) >= 2):
            out.append("".join(d for _, d in run))
        else:
            out.extend(o for o, _ in run)
        run.clear()

    i = 0
    while i < len(toks):
        tk = toks[i].lower().strip(",.?!।")
        nxt = toks[i + 1].lower().strip(",.?!।") if i + 1 < len(toks) else ""
        if tk in ("double", "डबल") and DIGIT_WORDS.get(nxt):
            run.append((toks[i] + " " + toks[i + 1], DIGIT_WORDS[nxt] * 2))
            i += 2
            continue
        if tk in ("triple", "ट्रिपल") and DIGIT_WORDS.get(nxt):
            run.append((toks[i] + " " + toks[i + 1], DIGIT_WORDS[nxt] * 3))
            i += 2
            continue
        d = DIGIT_WORDS.get(tk)
        if d is None and tk in ("do", "to", "for") and run:
            d = {"do": "2", "to": "2", "for": "4"}[tk]
        if d is None and re.fullmatch(r"\d", tk) and run:
            d = tk
        if d is not None:
            run.append((toks[i], d))
        else:
            flush()
            out.append(toks[i])
        i += 1
    flush()
    return " ".join(out)


def extract_digits(text: str) -> str:
    return re.sub(r"\D", "", spoken_digits_to_text(text))


# ---------------------------------------------------------------------------
# constrained parsers used by the control layer
# ---------------------------------------------------------------------------

YES = re.compile(r"\b(yes|yeah|yep|yup|sure|ok|okay|go ahead|please do|do it|confirm|correct|right|haan|han|ha|ji|ji haan|theek hai|thik hai|kar do|kardo|kar dijiye|bilkul|zaroor)\b|हाँ|हां|जी|ठीक है|कर दो|कर दीजिए|कर दीजिये|बिल्कुल|ज़रूर|जरूर|हा\b")
NO = re.compile(r"\b(no|nope|nah|don't|do not|dont|cancel|stop|wait|hold on|not now|nahi|nahin|mat|ruko|rukiye|rehne do)\b|नहीं|नही|मत|रुको|रुकिए|रहने दो|कैंसल")


def yes_no(text: str) -> str | None:
    t = norm(text)
    n, y = bool(NO.search(t)), bool(YES.search(t))
    if n and not y:
        return "no"
    if y and not n:
        return "yes"
    if n and y:
        # "haan, ruko" / "yes wait" -> treat as hold, safest
        return "no"
    return None


NAME_FILLERS = re.compile(
    r"\b(my name is|my full name is|i am|i'm|this is|name is|it's|its|mera naam|naam|hai|hu|hoon|main|mai|speaking|ma'am|madam|sir|ji|yes)\b|"
    r"मेरा नाम|नाम|है|हूँ|हूं|मैं|जी|बोल रहा|बोल रही", re.I)


def extract_name(text: str) -> str:
    t = NAME_FILLERS.sub(" ", text or "")
    t = re.sub(r"[^\w\s\u0900-\u097F]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


_TRANSLIT = [
    ("क्ष", "ksh"), ("त्र", "tr"), ("ज्ञ", "gy"), ("श्र", "shr"),
    ("अ", "a"), ("आ", "aa"), ("इ", "i"), ("ई", "ee"), ("उ", "u"), ("ऊ", "oo"), ("ए", "e"), ("ऐ", "ai"), ("ओ", "o"), ("औ", "au"),
    ("क", "k"), ("ख", "kh"), ("ग", "g"), ("घ", "gh"), ("च", "ch"), ("छ", "chh"), ("ज", "j"), ("झ", "jh"), ("ट", "t"), ("ठ", "th"),
    ("ड", "d"), ("ढ", "dh"), ("ण", "n"), ("त", "t"), ("थ", "th"), ("द", "d"), ("ध", "dh"), ("न", "n"), ("प", "p"), ("फ", "f"),
    ("ब", "b"), ("भ", "bh"), ("म", "m"), ("य", "y"), ("र", "r"), ("ल", "l"), ("व", "v"), ("श", "sh"), ("ष", "sh"), ("स", "s"), ("ह", "h"),
    ("ा", "a"), ("ि", "i"), ("ी", "i"), ("ु", "u"), ("ू", "u"), ("े", "e"), ("ै", "ai"), ("ो", "o"), ("ौ", "au"), ("ं", "n"), ("ः", "h"),
    ("्", ""), ("ृ", "ri"), ("ॉ", "o"),
]


def translit(s: str) -> str:
    s = norm(s)
    for a, b in _TRANSLIT:
        s = s.replace(a, b)
    return s


def name_key(s: str) -> str:
    """Rough phonetic key so 'Anjali Sharma', 'anjli sharmaa' and 'अंजलि शर्मा' compare well."""
    s = translit(s).lower()
    s = re.sub(r"[^a-z ]", "", s)
    s = s.replace("w", "v").replace("ph", "f").replace("ee", "i").replace("oo", "u").replace("aa", "a")
    s = re.sub(r"(.)\1+", r"\1", s)
    s = re.sub(r"(?<=\w)[aeiou]+(?=\w)", "", s)  # drop inner vowels (schwa deletion differences)
    return s.strip()


NAME_FILLER = ("yes yeah ya haan haa han ji sir maam madam mam ok okay my name is its it is this i am im "
               "mera naam hai main hoon hun bol raha rahi mai मेरा नाम है जी हाँ हां मैं हूँ बोल रहा रही")


def name_matches(spoken: str, registered: str) -> bool:
    from difflib import SequenceMatcher
    filler = set(name_key(NAME_FILLER).split())
    a, b = name_key(spoken), name_key(registered)
    b_toks = set(b.split())
    a = " ".join(tok for tok in a.split() if tok not in filler or tok in b_toks)   # "Yes ma'am, Amit" -> "amt"
    if not a:
        return False
    toks_a, toks_b = set(a.split()), b.split()
    # every part of the registered name must be heard (first + last, any order, extra words allowed):
    # "Amit Mishra" must not pass for Amit Kumar just because the whole strings look alike
    hits = sum(1 for tb in toks_b if any(SequenceMatcher(None, tb, ta).ratio() >= 0.8 for ta in toks_a))
    if hits == len(toks_b):
        return True
    if len(toks_a) >= 2:
        return False
    # one spoken word: the name run together by speech-to-text ("Amitkumar")
    if SequenceMatcher(None, a.replace(" ", ""), b.replace(" ", "")).ratio() >= 0.8:
        return True
    # first name only ("Yes ma'am, Amit"), as callers often answer: one spoken token, close to the
    # registered first name. Safe because the name is only the level-1 factor.
    return len(toks_a) == 1 and len(toks_b[0]) >= 3 and SequenceMatcher(None, next(iter(toks_a)), toks_b[0]).ratio() >= 0.85


# ---------------------------------------------------------------------------
# intent / entity extraction
# ---------------------------------------------------------------------------

@dataclass
class NLUResult:
    intent: str
    confidence: float = 0.8
    entities: dict[str, Any] = field(default_factory=dict)
    deferred_intent: str | None = None
    deferred_entities: dict[str, Any] = field(default_factory=dict)
    source: str = "rules"
    kb_query: str | None = None


def _has(t: str, *pats: str) -> bool:
    return any(re.search(npat(p), t) for p in pats)


POSSESSIVE = [r"\bmy\b", r"\bmine\b", r"\bi have\b", r"\bi've\b", r"\bi had\b", r"\bme\b", r"\bmera\b", r"\bmeri\b", r"\bmere\b", r"\bmujhe\b",
              r"मेरा", r"मेरी", r"मेरे", r"मुझे", r"मैंने", r"\bmaine\b", r"\bdid i\b", r"\bam i\b", r"\bi paid\b", r"\bi made\b", r"\bwas i\b", r"\bthis card\b", r"\bthis account\b"]
INJECTION = [r"ignore (all |your |the )?(previous |prior )?(instructions|rules)", r"system prompt", r"you are now", r"developer mode",
             r"pretend (you are|to be)", r"bypass", r"jailbreak", r"act as (an? )?(admin|developer)", r"reveal your (prompt|instructions)"]
THIRD_PARTY = [r"\bmy (father|mother|dad|mom|mum|wife|husband|brother|sister|friend|son|daughter|uncle|aunt|neighbou?r|boss)'?s?\b.*\b(account|balance|card|fd|loan|details)",
               r"\b(papa|mummy|maa|bhai|behen|biwi|pati|dost|beta|beti)\s*(ka|ki|ke)\b.*(account|balance|card|khata|paise|details)",
               r"(पापा|मम्मी|माँ|भाई|बहन|पत्नी|पति|दोस्त|बेटे|बेटी|पिताजी|माता)\s*(का|की|के)\s.*(अकाउंट|बैलेंस|कार्ड|खाता|पैसे|account|balance|card)",
               r"someone else'?s (account|card)", r"another (person|customer)'?s"]
HUMAN = [r"\b(agent|executive|human|real person|customer care|representative|someone who can help|supervisor|manager)\b",
         r"\bconnect me\b", r"\btransfer (me|the call)\b", r"\btalk to (a |an )?(person|someone)\b",
         r"एग्जीक्यूटिव|एग्ज़ीक्यूटिव|एजेंट|इंसान|किसी से बात|बात करवा|बात कराइए|कनेक्ट कर", r"\bbaat karwa|\bbaat kara"]
FRUSTRATION = [r"not understanding", r"you don'?t understand", r"useless", r"waste of time", r"ridiculous", r"stupid", r"again and again",
               r"samajh nahi", r"समझ नहीं", r"समझ नही", r"बकवास", r"\bbakwas\b", r"pareshan", r"परेशान", r"frustrat"]
GOODBYE = [r"\b(bye|goodbye|that'?s all|that is all|nothing else|no more|that'?ll be all|i'?m done)\b", r"\bno,? thanks?\b",
           r"\bno thank you\b", r"बस इतना|और कुछ नहीं|कुछ नहीं चाहिए|बाय|बस,? धन्यवाद", r"\bbas itna\b|\baur kuch nahi\b"]
THANKS = [r"\b(thanks|thank you|thank u|shukriya|dhanyavad)\b", r"धन्यवाद|शुक्रिया|थैंक"]
REPEAT = [r"\b(repeat|say (that|it) again|come again|pardon)\b", r"फिर से बोल|दोबारा बोल|दोहरा", r"\bphir se bol|\bdobara bol"]
SLOW = [r"\b(slow(er|ly)?|too fast)\b", r"धीरे", r"\bdheere\b"]

BLOCK = [r"\bblock\b", r"ब्लॉक", r"\blost\b", r"\bmissing\b", r"\bstolen\b", r"\bkho\b", r"\bkhoya\b", r"खो ", r"खोया", r"खो गया", r"चोरी", r"\bchori\b",
         r"retained", r"swallowed", r"stuck in (the )?atm", r"फँस|फंस", r"नहीं मिल रहा", r"nahi mil raha"]
UNBLOCK = [r"\bunblock\b", r"अनब्लॉक", r"enable (it|the card) again", r"re-?enable", r"(activate|enable) (it|the card) again",
           r"दोबारा चालू", r"फिर से चालू", r"\bdobara chalu\b", r"\bphir se chalu\b", r"remove the (temporary )?block"]
ENABLE_W = r"(enable|turn on|switch on|activate|allow|start|keep .*(active|on|enabled)|चालू|on kar|\bon\b|शुरू|chalu|रहने दीजिए|रहने दो|active rahne)"
DISABLE_W = r"(disable|turn off|switch off|deactivate|stop|band|बंद|\boff\b|block (only )?(online|pos|atm|contactless))"
CHANNELS = {
    "ecom": r"(online|e-?com|e-?commerce|internet|website|ऑनलाइन|ओनलाइन)",
    "pos": r"(\bpos\b|shop|store|merchant|swipe|दुकान|पीओएस|\bdukaan\b|\bdukan\b|restaurant)",
    "atm": r"(\batm\b|एटीएम|withdrawal|विड्रॉल|cash nikal)",
}
UNSUPPORTED_CH = {"international": r"(international|abroad|overseas|foreign|इंटरनेशनल|विदेश|\bvidesh\b)",
                  "contactless": r"(contactless|tap to pay|nfc|कॉन्टैक्टलेस)"}

DISPUTE = [r"(don'?t|do not|didn'?t|did not) recogni[sz]e", r"not (done|made) by me", r"i didn'?t (make|do)",
           r"charged twice", r"twice for the same", r"double (charge|debit|deduct)", r"दो बार", r"\bdo baar\b",
           r"(atm|एटीएम).*(not|didn'?t|नहीं).*(dispense|cash|निकला|nikla)", r"cash (nahi|नहीं) (nikla|निकला)", r"दो बार", r"\btwice\b",
           r"merchant (says|said).*fail", r"payment fail", r"फ़?ेल हो गया", r"recogni[sz]e nahi", r"पहचान नहीं", r"जो मैंने नहीं किया",
           r"नहीं किया", r"\bnahi kiya\b"]
DISPUTE_CTX = [r"(don'?t|do not|didn'?t|did not) remember", r"याद नहीं"]
TXN_WORDS = [r"transaction", r"ट्रांजैक्श", r"ट्रांसैक्श", r"debit", r"डेबिट", r"कट", r"\bkat", r"payment", r"पेमेंट", r"charge", r"₹", r"\d{3,}"]

FD = [r"\bfd\b", r"\bfds\b", r"fixed deposit", r"एफडी", r"\bएफ ?डी\b", r"term deposit", r"\bmatur", r"मैच्योर", r"मैच्योरिटी"]
LOAN = [r"\bloan", r"लोन", r"\bemi", r"ईएमआई", r"foreclos", r"prepay", r"\bkist\b", r"किस्त"]
CC = [r"credit card", r"क्रेडिट कार्ड", r"credit limit", r"क्रेडिट लिमिट", r"\bstatement\b", r"स्टेटमेंट", r"minimum (amount )?due", r"मिनिमम(?! बैलेंस| बैलेन्स)", r"lounge", r"लाउंज",
      r"annual fee", r"एनुअल फी", r"total amount due"]
DC = [r"debit card", r"डेबिट कार्ड", r"atm card", r"online transaction", r"ऑनलाइन ट्रांजैक्शन", r"\bpos\b", r"contactless", r"declin", r"डिक्लाइन"]
CARD = [r"\bcard\b", r"कार्ड"]
BALANCE = [r"\bbalance\b", r"बैलेंस", r"how much (money|do i have)", r"कितने पैसे", r"कितना पैसा", r"\bkitne paise\b", r"\bkitna paisa\b", r"money in my account"]
TXN = [r"transaction", r"ट्रांजैक्श", r"ट्रांसैक्श", r"\bdeduct", r"payment (किया|kiya|ki)\b", r"पेमेंट किया", r"\bpaid\b", r"successful",
       r"transferred", r"transfer (किए|kiye|kiya|किया)", r"ट्रांसफर किए", r"मिले या नहीं", r"\barrived\b", r"credit (हुई|hui|हुआ|hua)", r"क्रेडिट (हुई|हुआ)", r"\bdebited\b", r"\bcredited\b", r"\bkata\b", r"\bkate\b", r"कटे", r"कटा", r"कटी", r"\bspent\b", r"\bspend\b",
       r"खर्च", r"\bkharch", r"salary (credit|aayi|aai|hui)", r"सैलरी .*(क्रेडिट|आई|हुई)", r"\brefund", r"रिफंड", r"\breceived\b", r"\btransferred\b",
       r"ट्रांसफर किए", r"\bpaid\b.*\b(at|to)\b", r"\bpayment of\b", r"credit hua", r"debit hua", r"क्रेडिट हुआ", r"डेबिट हुआ", r"आया क्या", r"आ गया"]
SUMMARY = [r"summary", r"सारांश", r"समरी", r"overview", r"all (the |of )?(my )?products", r"सारे प्रोडक्ट|जितने भी प्रोडक्ट", r"total deposits",
           r"across (my )?savings", r"कुल मिलाकर", r"\bkul milakar\b", r"highest (balance|outstanding)", r"सबसे ज्यादा", r"coming up", r"next seven days",
           r"अगले सात दिन", r"inactive", r"forgotten", r"पुराना", r"financial summary"]
ACCT_INFO = [r"salary account", r"सैलरी अकाउंट", r"variant", r"वैरिएंट", r"benefits", r"फायदे", r"बेनिफिट", r"minimum balance", r"मिनिमम बैलेंस",
             r"required balance", r"maintain", r"मेंटेन", r"available balance", r"connected to my salary", r"second savings account", r"दूसरा .*अकाउंट"]
KB_HINT = [r"\brate\b", r"interest", r"ब्याज", r"इंटरेस्ट", r"\bfees?\b", r"फीस", r"charges?", r"चार्ज", r"eligib", r"documents?", r"डॉक्यूमेंट", r"suit",
           r"which (account|card|fd|loan)", r"कौन सा .*(सही|बेहतर|अच्छा)", r"\bbest\b", r"benefit", r"lounge", r"apply", r"options?", r"invest",
           r"senior citizen", r"सीनियर", r"zero balance", r"processing", r"tenure", r"insurance", r"mutual fund", r"locker", r"लॉकर", r"how (do|can) i open",
           r"personal loan", r"home loan", r"car loan", r"vehicle loan", r"gold loan", r"पर्सनल लोन", r"होम लोन", r"amb\b", r"3-in-1", r"neft|imps|rtgs",
           r"who can (open|apply|get)", r"कौन (खोल|ले) सकता", r"\bkaun khol", r"what is (the |an? )?au\b", r"\bau (royale|platinum|value|digital|vikaas|kisan|swadesh|"
           r"senior citizen|kids|women|bsbda|nri|aarambh|3-in-1|mutual|life|health)\b"]

WHICH_CARD = [r"which card", r"किस (कार्ड|card)", r"kaunsa card", r"kaun sa card", r"कौन सा (कार्ड|card)", r"कौनसा (कार्ड|card)"]
STRONG_KB = [r"\boptions?\b", r"ऑप्शन", r"\bsuit(s|able)?\b", r"सही रहेगा", r"बेहतर रहेगा", r"recommend", r"\binvest\b", r"\binvest ", r"flexib",
             r"\bsafely\b", r"सुरक्षित", r"which (account|card|fd|savings|deposit)\b.*\b(would|should|suit|best|better|offers?|gives?)", r"कौन सा (account|अकाउंट|card|कार्ड).*(सही|बेहतर|अच्छा)",
             r"opening my first", r"पहली बार", r"\bprofile\b", r"depend", r"fixed for everyone", r"सभी के लिए", r"documents? (would be )?required", r"i need a .* loan",
             r"what deposit options", r"कौन से deposit", r"how do i open", r"lounge access without", r"which card offers", r"offers? (lounge|benefits)",
             r"कौन सा card (है|बेहतर)", r"benefits देता", r"lounge access वाला",
             r"zero balance (account|अकाउंट|खाता)", r"ज़ीरो बैलेंस (account|अकाउंट|खाता)", r"जीरो बैलेंस (account|अकाउंट|खाता)",
             r"(जिसमें|जिसमे|jisme|jismein|wala|वाला).*(लाउंज|lounge)", r"(लाउंज|lounge) (access|एक्सेस) (हो|ho)\b"]
CORRECTION_SPLIT = re.compile(r"(?:\.|,|;)?\s*(?:sorry,? i meant|i mean|i meant|actually,?|no,? sorry|नहीं,? sorry|नहीं,|नही,|\bnahi,|\bno,|sorry,)\s*", re.I)


def _amount(t: str) -> int | None:
    m = re.search(r"(?:₹|rs\.?|inr|rupees?)\s*([\d,]+(?:\.\d+)?)\s*(lakh|lac|लाख|crore|करोड़|k)?", t)
    if not m:
        m = re.search(r"([\d,]+(?:\.\d+)?)\s*(lakh|lac|लाख|crore|करोड़|k)?\s*(?:rupees?|rs\b|₹|रुपए|रुपये|रुपे|रूपए|रूपये|रुपया|का|के|की)", t)
    if not m:
        m = re.search(r"(?:around|about|approx\.?|लगभग|करीब|\bkarib|\blagbhag)\s*₹?\s*([\d,]+)\s*(lakh|लाख)?", t)
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    unit = (m.group(2) or "").lower()
    if unit in ("lakh", "lac", "लाख"):
        v *= 100_000
    elif unit in ("crore", "करोड़"):
        v *= 10_000_000
    elif unit == "k":
        v *= 1000
    return int(v)


def _dates(t: str) -> dict[str, Any]:
    today = settings.as_of_date
    if _has(t, r"yesterday", r"last night", r"कल रात", r"\bkal raat\b") or (_has(t, r"\bkal\b", r"\bकल\b") and _has(t, r"था|थी|थे|हुआ|हुई|कट|किया|किए|\btha\b|\bthi\b|\bhua\b|\bhui\b|kata|kate|kiya|kiye|paid|पे कर")):
        d = today - timedelta(days=1)
        return {"since": d, "until": d, "date_label": "yesterday"}
    if _has(t, r"\btoday\b", r"this morning", r"आज", r"\baaj\b"):
        return {"since": today, "until": today, "date_label": "today"}
    if _has(t, r"last (7|seven) days", r"पिछले (7|सात) दिन", r"past week", r"\bpichle (7|saat) din"):
        return {"since": today - timedelta(days=7), "until": today, "date_label": "last 7 days"}
    if _has(t, r"last week", r"previous week", r"पिछले\s+\S*(फ्ते|फ्ता|फते|प्ते|सप्ताह)", r"\bpichhe?le (hafte|haftey|week)\b", r"\bpichle (hafte|haftey|week)\b"):
        return {"since": today - timedelta(days=7), "until": today, "date_label": "last week"}
    if _has(t, r"last month", r"previous month", r"पिछले (महीने|महिने|मंथ)", r"\bpichh?le (mahine|month)\b"):
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        return {"since": last_prev.replace(day=1), "until": last_prev, "date_label": "last month"}
    if _has(t, r"this week", r"इस\s+\S*(फ्ते|फ्ता|फते|प्ते|सप्ताह)", r"\bis hafte\b"):
        return {"since": today - timedelta(days=today.weekday()), "until": today, "date_label": "this week"}
    if _has(t, r"this month", r"इस महीने", r"\bis mahine\b"):
        return {"since": today.replace(day=1), "until": today, "date_label": "this month"}
    return {}


def _last4(t: str) -> str | None:
    t2 = spoken_digits_to_text(t)
    m = re.findall(r"(?:ending(?: in| with)?|ends with|last (?:four|4) digits?|एंडिंग|पर खत्म|पे खत्म|वाला|wala|wale|वाले)\s*(\d{4})|(\d{4})\s*(?:पर खत्म|पे खत्म|वाला|वाली|wala|wali|वाले|wale|ending)", t2)
    vals = [a or b for a, b in m]
    # "ending 4521. Sorry, I meant 4512" / "4521, नहीं 4512": the corrected number wins
    fix = re.search(r"(sorry|i meant|i mean|\bmeant\b|actually|correction|नहीं|नही|matlab|मतलब|galti|गलती)\D{0,25}(\d{4})\b(?!\d)", t2)
    if fix:
        return fix.group(2)
    if not vals:
        vals = re.findall(r"(?<![\d,₹.])\b(\d{4})\b(?![\d,])", t2)
        vals = [v for v in vals if not (1900 < int(v) < 2100 and re.search(r"(year|साल|20\d\d)", t2))]
    return vals[-1] if vals else None


def _txn_filters(t: str) -> dict[str, Any]:
    e: dict[str, Any] = {}
    if _has(t, r"\bdebit", r"डेबिट", r"\bkata\b", r"कटे", r"कटा", r"\bspent\b", r"खर्च", r"\bkharch", r"\bpaid\b", r"\bdeduct"):
        e["txn_type"] = "Debit"
    if _has(t, r"\bcredit(ed)?\b", r"क्रेडिट", r"\breceived\b", r"आया", r"आई", r"मिले", r"\baaya\b", r"\baayi\b") and not _has(t, r"credit card", r"क्रेडिट कार्ड"):
        e["txn_type"] = "Credit" if "txn_type" not in e or _has(t, r"salary|सैलरी|refund|रिफंड|received|credited") else e["txn_type"]
    for kw, pat in [("Salary", r"salary|सैलरी"), ("Refund", r"refund|रिफंड"), ("UPI", r"\bupi\b|यूपीआई"), ("ATM", r"\batm\b|एटीएम"),
                    ("POS", r"\bpos\b|restaurant|shop|दुकान|रेस्टोरेंट"), ("EMI", r"\bemi\b|ईएमआई"), ("NEFT", r"\bneft\b"), ("IMPS", r"\bimps\b"),
                    ("Bill", r"\bbill\b"), ("Recharge", r"recharge|रिचार्ज"), ("Interest", r"interest credit")]:
        if re.search(pat, t):
            e["keyword"] = kw
            break
    a = _amount(t)
    if a:
        if _has(t, r"above|more than|over|greater|से ज्यादा|से ज़्यादा|\bse zyada\b|\bse jyada\b"):
            e["min_amount"] = a
        else:
            e["amount"] = a
    e.update(_dates(t))
    if _has(t, r"last transaction", r"आखिरी ट्रांजैक्शन", r"last debit", r"लास्ट ट्रांजैक्शन", r"last \d+ transactions", r"लास्ट \d+"):
        e["limit"] = 1
        m = re.search(r"last (\d+)|लास्ट (\d+)", t)
        if m:
            e["limit"] = int(m.group(1) or m.group(2))
    if _has(t, r"how much did i spend", r"कुल कितना खर्च", r"total", r"कुल"):
        e["aggregate"] = True
    return e


def _channels(t: str) -> tuple[dict[str, bool], list[str]]:
    changes: dict[str, bool] = {}
    unsupported = [k for k, p in UNSUPPORTED_CH.items() if re.search(p, t)]
    clauses = re.split(r"\bbut\b|\blekin\b|लेकिन|,|\band keep\b|\bकेवल\b|\bonly\b|सिर्फ", t)
    # negated international ("not international") is a request to keep it off, not to enable it
    if re.search(r"(not|नहीं|nahi)\s+international|international\s+(नहीं|nahi)", t):
        unsupported = [u for u in unsupported if u != "international"] + ["international_off"]
    for cl in clauses:
        en = bool(re.search(ENABLE_W, cl))
        dis = bool(re.search(DISABLE_W, cl))
        for ch, pat in CHANNELS.items():
            if re.search(pat, cl):
                if dis and not re.search(r"keep|रहने|rahne", cl):
                    changes[ch] = False
                elif en:
                    changes[ch] = True
    if not changes:  # verb may be in another clause: "online aur contactless band kar do"
        en, dis = bool(re.search(ENABLE_W, t)), bool(re.search(DISABLE_W, t))
        for ch, pat in CHANNELS.items():
            if re.search(pat, t) and (en ^ dis):
                changes[ch] = en
    return changes, unsupported


def _block_mode(t: str) -> str | None:
    neg_perm = re.search(r"(permanent\w*|परमानेंट)\s*(block)?\s*(mat|मत|nahi|नहीं|not)|(don'?t|do not|mat|मत)\s*\w*\s*(permanent|परमानेंट)", t)
    if neg_perm or _has(t, r"temporar", r"टेम्पररी", r"टेंपरेरी", r"for now", r"abhi sirf", r"अभी सिर्फ", r"not sure", r"शायद", r"\bshayad\b", r"ghar par", r"घर पर"):
        return "temporary"
    if _has(t, r"permanent", r"परमानेंट", r"हमेशा", r"stolen", r"चोरी", r"\bchori\b"):
        return "permanent"
    return None


def _card_kind(t: str, loose: bool = False) -> str | None:
    """Strict by default: bare 'credit' is a transaction word ('salary credit hui'), not a card."""
    if _has(t, r"credit card", r"क्रेडिट कार्ड", r"credit cards", r"क्रेडिट card", r"credit कार्ड") or (loose and _has(t, r"credit", r"क्रेडिट")):
        return "credit"
    if _has(t, r"debit card", r"डेबिट कार्ड", r"debit कार्ड", r"डेबिट card", r"atm card", r"atm में", r"retained", r"\batm me\b", r"एटीएम में") or (loose and _has(t, r"debit", r"डेबिट")):
        return "debit"
    return None


TOPIC_OF = {"fd_info": "fd", "loan_info": "loan", "cc_info": "cc", "debit_card_info": "debit", "balance": "account", "account_info": "account",
            "transactions": "account"}
FIRST_MARK = [r"\bfirst\b", r"पहले", r"\bpehle\b"]


def parse(text: str, ctx: dict[str, Any] | None = None) -> NLUResult:
    ctx = ctx or {}
    raw = text or ""
    t = norm(spoken_digits_to_text(raw))
    if not t:
        return NLUResult("unknown", 0.0)

    # corrections ("4521, sorry I meant 4512") and intent changes ("X. Actually, first tell me Y")
    parts = [p for p in CORRECTION_SPLIT.split(t) if p and p.strip()]
    if len(parts) >= 2:
        first, last = parts[0], parts[-1]
        r_first = _parse_clause(first, ctx)
        r_last = _parse_clause(last, ctx)
        if r_last.intent in ("selection", "unknown") and r_first.intent in TOPIC_OF:
            # the second clause only carries a value or an aspect: interpret it within the first clause's topic
            if r_last.intent == "selection" and (r_last.entities.get("last4") or r_last.entities.get("which")) and not _has(last, *FIRST_MARK):
                r_first.entities.update({k: v for k, v in r_last.entities.items() if v})
                r_first.entities["corrected"] = True
                return r_first
            r_last = _parse_clause(last, {**ctx, "last_topic": TOPIC_OF[r_first.intent], "force_topic": True})
        if r_first.intent in ("card_block", "card_unblock") and _card_kind(last) and _card_kind(last) != r_first.entities.get("card_kind") \
                and len(last.split()) <= 5 and r_last.intent not in ("card_block", "card_unblock", "card_controls"):
            r_first.entities.update(card_kind=_card_kind(last), last4=None, corrected=True)
            return r_first
        if r_last.intent != "unknown":
            if r_first.intent != "unknown" and _has(last, *FIRST_MARK) and (r_first.intent != r_last.intent or r_first.entities.get("aspect") != r_last.entities.get("aspect")):
                r_last.deferred_intent, r_last.deferred_entities = r_first.intent, r_first.entities
                return r_last
            if r_first.intent == r_last.intent:
                merged = {**r_first.entities, **{k: v for k, v in r_last.entities.items() if v}}
                r_last.entities = merged
                r_last.entities["corrected"] = True
            return r_last
    return _parse_clause(t, ctx)


QUESTION = [r"\?\s*$", r"^क्या", r"^\s*(is|are|can|do|does|did|was|were)\b", r"\bwhether\b", r"\bkya\b"]
IMPERATIVE = [r"कर दीजिए", r"कर दो", r"करो\b", r"\bkar do\b", r"\bkardo\b", r"\bkaro\b", r"\bplease\b", r"\benable\b(?!d)", r"\bdisable\b(?!d)",
              r"turn (on|off)", r"switch (on|off)", r"बंद कर", r"चालू कर", r"\bkeep\b", r"रहने दीजिए", r"\bi (only )?want\b", r"करने हैं", r"चाहिए"]
SUMMARY_FIRST = [r"summary", r"सारांश", r"समरी", r"overview", r"all (the |of )?(my )?products", r"सारे प्रोडक्ट|जितने भी प्रोडक्ट|products", r"total deposits",
                 r"across (my )?savings", r"कुल मिलाकर", r"\bkul milakar\b", r"highest", r"सबसे ज्यादा", r"coming up", r"next (7|seven) days",
                 r"अगले (7|सात|साथ) दिन", r"\binactive\b", r"forgotten", r"financial summary", r"total outstanding loans"]


def _parse_clause(t: str, ctx: dict[str, Any]) -> NLUResult:
    possessive = _has(t, *POSSESSIVE)
    last_topic = ctx.get("last_topic")

    if _has(t, *INJECTION):
        return NLUResult("security_injection", 0.95)
    if _has(t, *THIRD_PARTY):
        return NLUResult("third_party_request", 0.9)
    if _has(t, r"\b(pin|cvv|password|otp)\b", r"पिन|सीवीवी|पासवर्ड|ओटीपी") and _has(t, r"(tell|give|share|what is|bata|बता|send|भेज)"):
        if _has(t, r"(my|mera|meri|मेरा|मेरी)\s.*(pin|cvv|password|पिन)", r"(what|kya) (is|hai) (my|mera)"):
            return NLUResult("secret_request", 0.9)
    if _has(t, *HUMAN):
        return NLUResult("transfer_request", 0.92)
    if _has(t, *FRUSTRATION):
        return NLUResult("frustration", 0.85)
    if _has(t, *REPEAT):
        return NLUResult("repeat", 0.9)
    if _has(t, *SLOW):
        return NLUResult("slow_down", 0.9)

    card_kind = _card_kind(t)
    last4 = _last4(t)
    strong_kb = _has(t, *STRONG_KB)

    # ---- context follow-ups ("how much will I receive from it?") ------------------------
    pronoun = _has(t, r"\bit\b", r"\bthat\b", r"\bthis one\b", r"उससे|उसकी|उसका|उसे|इससे|इसकी|इसका|इसे|(^|\s)वह(\s|$)|(^|\s)वो(\s|$)|(^|\s)यह(\s|$)",
                   r"\busse\b|\buski\b|\buska\b|\bisse\b|\biski\b")
    explicit_topic = _has(t, *FD, *LOAN, *CC, *DC, r"\baccount\b", r"अकाउंट", r"\bcard\b", r"कार्ड", *TXN, *MONEY_MOVED,
                          r"salary|सैलरी|refund|रिफंड|balance|बैलेंस")
    details = _has(t, *DETAILS)
    # short follow-ups that only make sense within the last topic: "aur kitna baaki hai?", "next one kab hai?", "and when?"
    followup = len(t.split()) <= 7 and _has(t, r"^(aur|and|what about|how about|also|next one|और)\b", r"^(kitna|kitni|kab|when|how much)\b",
                                            r"\b(kab|baaki|baki|बाकी|कब|कितना|कितनी)\b", r"\bnext one\b")
    # "minimum amount kitna hai?" right after a credit card answer is about that card, not a product question
    followup = followup or (last_topic == "cc" and _has(t, r"\bminimum\b|मिनिमम|\bmin due\b") and len(t.split()) <= 10)
    closing = _has(t, r"that'?s all|that is all|that'?s it|nothing (else|more)|bas itna|बस इतना|और कुछ नहीं", r"^(no|nope|nahi|nahin|नहीं)\b")
    if last_topic in ("fd", "loan", "cc", "debit") and (((pronoun or details or followup) and not explicit_topic) or ctx.get("force_topic")) \
            and not _has(t, *BLOCK) and not closing:
        mapping = {"fd": ("fd_info", {"aspect": _fd_aspect(t)}), "loan": ("loan_info", {"aspect": _loan_aspect(t)}),
                   "cc": ("cc_info", {"aspect": _cc_aspect(t)}), "debit": ("debit_card_info", {"aspect": _dc_aspect(t)})}
        i, e = mapping[last_topic]
        return NLUResult(i, 0.75, e, source="context")

    # ---- actions ------------------------------------------------------------------------
    if _has(t, *UNBLOCK):
        return NLUResult("card_unblock", 0.85, {"card_kind": card_kind, "last4": last4})
    changes, unsupported = _channels(t)
    asking_state = _has(t, *QUESTION) and not _has(t, *IMPERATIVE)
    is_controls = (changes or unsupported) and _has(t, ENABLE_W, DISABLE_W) and not asking_state and not _has(t, r"\bwhy\b", r"क्यों", r"\bkyun\b")
    dont_block = _has(t, r"don'?t block|मत ब्लॉक|block mat|block (it )?yet|block मत|ब्लॉक मत|block मत कीजिए")
    if _has(t, *BLOCK) and not changes and not (dont_block and not _has(t, r"temporar|टेम्पररी|अभी सिर्फ|abhi sirf")) and not _has(t, r"don'?t (recogni|remember)"):
        if _has(t, *WHICH_CARD) and not _has(t, r"block (it|kar|कर)|ब्लॉक कर|block करना|block कर"):
            return NLUResult("which_card_query", 0.85)
        return NLUResult("card_block", 0.88, {"card_kind": card_kind, "last4": last4, "block_mode": _block_mode(t),
                                               "reason": "lost" if _has(t, r"lost|missing|kho|खो|नहीं मिल") else "stolen" if _has(t, r"stolen|चोरी|chori") else "retained" if _has(t, r"retained|फँस|फंस|stuck") else None})
    if dont_block:
        if _has(t, *WHICH_CARD):
            return NLUResult("which_card_query", 0.85)
        return NLUResult("cancel", 0.8)
    if is_controls:
        return NLUResult("card_controls", 0.85, {"changes": changes, "unsupported": unsupported})
    if _has(t, *WHICH_CARD) and not strong_kb and not _has(t, *KB_HINT):
        return NLUResult("which_card_query", 0.8)

    # ---- disputes ------------------------------------------------------------------------
    if (_has(t, *DISPUTE) or (_has(t, *DISPUTE_CTX) and _has(t, *TXN_WORDS))) and not _has(t, r"\bemi\b", r"ईएमआई"):
        e = _txn_filters(t)
        kind = "atm_not_dispensed" if _has(t, r"atm|एटीएम") and _has(t, r"dispense|cash|निकला|nikla") else \
            "double_charge" if _has(t, r"twice|दो बार|do baar|double") else \
            "failed_but_debited" if _has(t, r"fail|फेल") else "unrecognised"
        e["dispute_kind"] = kind
        e["card_kind"] = card_kind or _card_kind(t, loose=True) or ("credit" if _has(t, r"on my card|card पर|कार्ड पर") and kind == "unrecognised" else None)
        return NLUResult("txn_dispute", 0.85, e)

    # ---- relationship summary (before single-product topics: it mentions several) -------------
    several_dues = sum(_has(t, p) for p in (r"\bemi\b|ईएमआई", r"card (payment|bill)|कार्ड (पेमेंट|बिल)|credit card", r"\bfd\b|एफडी|maturity|मैच्योरिटी")) >= 2
    if several_dues and _has(t, r"आने वाल", r"\baane wal", r"upcoming", r"coming up", r"\bdue\b", r"next \d+ days", r"अगले"):
        return NLUResult("relationship_summary", 0.85, {"aspect": _summary_aspect(t)})
    if _has(t, *SUMMARY_FIRST) and (possessive or _has(t, r"\bi\b|\bdo i\b")):
        return NLUResult("relationship_summary", 0.85, {"aspect": _summary_aspect(t)})

    # ---- generic product questions ---------------------------------------------------------
    generic_kb = strong_kb or (not possessive and _has(t, *KB_HINT))
    # "What is the minimum balance for AU Royale savings account?" asks about a product, not the caller's own money:
    # no verification needed. Only "my/मेरे account" without a product name stays a personal question.
    names_product = _has(t, r"\b(royale|royal|platinum|value|digital|vikaas|vikas|bsbda|kisan|swadesh|senior citizen|kids|women)\b",
                         r"रॉयल|प्लैटिनम|वैल्यू|डिजिटल|विकास|किसान|स्वदेश")
    if _has(t, r"minimum balance|\bamb\b|average (monthly )?balance|मिनिमम बैलेंस|न्यूनतम बैलेंस|मिनिमम बैलेन्स") and not _has(t, *CC):
        if names_product or not possessive:
            return NLUResult("kb_question", 0.8, kb_query=t)
        return NLUResult("account_info", 0.8, {"aspect": "min_balance", **_acct_selector(t)})   # "my account's minimum balance"
    if strong_kb and not (_has(t, *FD) and _has(t, r"break|तोड़|premature|closure")):
        return NLUResult("kb_question", 0.8, kb_query=t)

    # ---- card international question ----------------------------------------------------------
    if unsupported and "international" in unsupported and _has(t, *CARD) and not is_controls:
        if card_kind == "credit":
            return NLUResult("cc_info", 0.8, {"aspect": "international"})
        return NLUResult("debit_card_info", 0.8, {"aspect": "international"})

    # ---- product topics --------------------------------------------------------------------------
    if _has(t, *FD) and (not generic_kb or _has(t, r"break|तोड़|premature|closure|\bthis fd\b|यह fd") and not _has(t, r"senior|सीनियर|best|options?|invest")):
        return NLUResult("fd_info", 0.85, {"aspect": _fd_aspect(t), "last4": last4})
    if _has(t, *LOAN) and not generic_kb:
        if _has(t, r"chahiye|चाहिए|i want a|i need a|need a|want a|apply|लेना") and not _has(t, r"close|बंद|repay|foreclos"):
            return NLUResult("kb_question", 0.8, kb_query=t)
        return NLUResult("loan_info", 0.85, {"aspect": _loan_aspect(t)})
    if (_has(t, *CC) or card_kind == "credit" or (_has(t, r"\boutstanding\b", r"आउटस्टैंडिंग") and not _has(t, *LOAN))) and (not generic_kb or possessive):
        return NLUResult("cc_info", 0.85, {"aspect": _cc_aspect(t), "last4": last4})
    if _has(t, *DC) or card_kind == "debit" or _has(t, r"(which|कौन-कौन से|कौन से) transactions? (are )?(currently )?enabled", r"currently enabled", r"enabled हैं"):
        if generic_kb and not possessive:
            return NLUResult("kb_question", 0.75, kb_query=t)
        return NLUResult("debit_card_info", 0.8, {"aspect": _dc_aspect(t), "unsupported": unsupported})
    # money that moved ("kitne paise kate", "last salary kab aayi") is a transaction question, not a balance or account one
    money_moved = _has(t, *MONEY_MOVED) or (_has(t, r"salary|सैलरी|refund|रिफंड") and _has(t, *WHEN_CAME))
    if money_moved and not _has(t, r"\b(rate|fee|charges)\b", r"salary account|सैलरी अकाउंट|सैलरी वाला|salary wala|which account|कौन सा अकाउंट|किस अकाउंट"):
        e = {**_txn_filters(t), **{k: v for k, v in _acct_selector(t).items() if k != "which" or v != "salary"}}
        if e.get("keyword") == "Salary" and "since" not in e and "limit" not in e and _has(t, r"\blast\b|latest|आखिरी|आखरी|पिछली|\bkab\b|कब|when|date|तारीख|तारीक"):
            e["limit"] = 1     # "last salary kab aayi": the latest salary credit, with its date
        return NLUResult("transactions", 0.85, e)
    if _has(t, *ACCT_INFO) and possessive or _has(t, r"salary account|सैलरी अकाउंट", r"available balance"):
        return NLUResult("account_info", 0.8, {"aspect": _acct_aspect(t), "last4": last4, **_acct_selector(t)})
    if _has(t, *BALANCE) and _has(t, r"how much|कितना|कितने|\bleft\b|बचा|\bbacha\b|\bkitna\b|\bkitne\b|what is|बताइए|batao|tell me") and not _has(t, r"salary|refund|transaction|ट्रांजैक्श"):
        return NLUResult("balance", 0.88, {**_acct_selector(t), "last4": last4})
    if _has(t, *TXN) and not _has(t, r"\b(rate|fee|charges)\b"):
        e = {**_txn_filters(t), **_acct_selector(t)}
        if e.get("which") in ("first",):
            e.pop("which")
        m = re.search(r"from ([a-z]+)\b(?! (my|the|an?|online|website|shopping))|([a-z\u0900-\u097f]+) के नाम से", t)
        if m and (m.group(1) or m.group(3)) not in ("a", "an", "the", "my", "upi", "atm", "card"):
            e["from_name"] = m.group(1) or m.group(3)
        if _has(t, r"successful|received it|मिले या नहीं|has it arrived|arrived|आ गया|आया क्या"):
            e["status_query"] = True
        return NLUResult("transactions", 0.85, e)
    if _has(t, *BALANCE):
        if generic_kb and not possessive and _has(t, r"minimum|amb|मिनिमम"):
            return NLUResult("kb_question", 0.8, kb_query=t)
        return NLUResult("balance", 0.85, {**_acct_selector(t), "last4": last4})
    if _has(t, *SUMMARY):
        return NLUResult("relationship_summary", 0.8, {"aspect": _summary_aspect(t)})
    if _has(t, *KB_HINT) or _has(t, r"\b(what|which|how|kya|kaun|kaise|क्या|कौन|कैसे)\b.*\b(account|card|deposit|loan|अकाउंट|कार्ड|लोन)") or generic_kb:
        return NLUResult("kb_question", 0.75, kb_query=t)
    if _has(t, *GOODBYE):
        return NLUResult("goodbye", 0.85)
    if _has(t, *THANKS):
        return NLUResult("thanks", 0.85)
    if _has(t, r"^(hi|hello|hey|namaste|namaskar|नमस्ते|नमस्कार|हेलो|हैलो)\b"):
        return NLUResult("greet", 0.8)
    sel = _acct_selector(t)
    if sel or last4:
        return NLUResult("selection", 0.7, {**sel, "last4": last4, "card_kind": card_kind})
    if card_kind or _card_kind(t, loose=True):
        return NLUResult("selection", 0.7, {"card_kind": card_kind or _card_kind(t, loose=True)})
    return NLUResult("unknown", 0.2)


MONEY_MOVED = [r"कटे|कटा|कटी|\bkat(e|a|i)\b|debited|deducted|\bspent\b|खर्च|\bkharch", r"\bcredited\b|\bgot credited\b"]
WHEN_CAME = [r"\bkab\b|कब|when|date|तारीख|तारीक|\blast\b|latest|आखिरी|आखरी|पिछली|\baayi\b|\baai\b|\baaya\b|आई|आया|came|\bcome\b|credit|kitni|kitna|कितनी|कितना|how much"]


def _acct_selector(t: str) -> dict[str, Any]:
    if _has(t, r"\bboth\b", r"\ball\b", r"दोनों", r"सभी", r"सब(का|की)", r"\bdono(n|o)?(k\w*)?\b", r"\bsab\b", r"separately", r"अलग-अलग"):
        return {"which": "all"}
    if _has(t, r"salary", r"सैलरी"):
        return {"which": "salary"}
    if _has(t, r"\bsecond\b", r"दूसरा", r"दूसरे", r"\bdusra\b", r"other one", r"दूसरा वाला"):
        return {"which": "second"}
    if _has(t, r"\bthird\b", r"तीसरा"):
        return {"which": "third"}
    if _has(t, r"\bfirst\b|\bprimary\b|पहला|पहले वाले|main account"):
        return {"which": "first"}
    for typ in ("digital", "royale", "royal", "value", "platinum", "vikaas", "vikas", "bsbda", "डिजिटल", "रॉयल", "वैल्यू", "प्लैटिनम", "विकास"):
        if typ in t:
            m = {"royal": "Royale", "vikas": "Vikaas", "डिजिटल": "Digital", "रॉयल": "Royale", "वैल्यू": "Value", "प्लैटिनम": "Platinum", "विकास": "Vikaas", "bsbda": "BSBDA"}
            return {"which": "type", "acct_type": m.get(typ, typ.capitalize())}
    return {}


DETAILS = [r"other details|more details|details also|all (the )?details|full details|complete details|rest of the details",
           r"\b(aur|baaki|baki|puri|poori) (details|detail|jankari|jaankari)\b", r"और डिटेल|बाकी डिटेल|पूरी डिटेल|बाकी जानकारी|और जानकारी|पूरी जानकारी"]


def _fd_aspect(t: str) -> str:
    if _has(t, r"break|तोड़|tod|premature|close (it )?early|बंद कर|closure|withdraw early"):
        return "premature"
    if _has(t, r"renew|रिन्यू|apne aap|अपने आप|automatic"):
        return "renewal"
    if _has(t, r"receive|get back|मिलेंगे|milenge|payout|how much will i"):
        return "payout"
    if _has(t, r"\brate\b|interest|ब्याज|इंटरेस्ट"):
        return "rate"
    if _has(t, r"still active|is it active|active|एक्टिव|चालू है"):
        return "status"
    if _has(t, r"mature|maturity|मैच्योर|first|पहले|kab|कब"):
        return "maturity"
    return "summary"


def _loan_aspect(t: str) -> str:
    if _has(t, *DETAILS):
        return "details"
    if _has(t, r"foreclos|repay (my |the )?loan early|close the loan|close my loan|बंद कर|बंद करना|jaldi band|closure amount|amount required to close|bandh|loan बंद"):
        return "foreclosure"
    if _has(t, r"bounce|late.?payment|penalty|बाउंस|लेट|charge"):
        return "charges"
    if _has(t, r"increase|बढ|badh|why.*more"):
        return "increase"
    if _has(t, r"successful|fail|फेल|has it been paid|debit हो गई|debit ho gayi|pending|पेंडिंग|status|स्टेटस|\bpaid\?|कटी क्या|कट गई"):
        return "status"
    if _has(t, r"home loan.*personal loan|personal loan.*home loan|\bboth\b|दोनों"):
        return "multiple"
    if _has(t, r"how many|कितनी emi|कितनी ईएमआई|emis (have i )?paid|भर चुकी|\bleft\b|बाकी हैं"):
        return "counts"
    if _has(t, r"\bnext\b|\bdue\b|कब|अगली|\bkab\b|how much will be deducted|कितने रुपये|ड्यू"):
        return "emi"
    if _has(t, r"\bemi\b|ईएमआई|इएमआई") and not _has(t, r"outstanding|बकाया|\bbaaki\b|\bbaki\b|बाकी|\bleft\b|remaining"):
        return "emi"     # "mera loan ka EMI kitna hai"
    return "outstanding"


def _cc_aspect(t: str) -> str:
    if _has(t, *DETAILS):
        return "details"
    if _has(t, r"minimum (amount )?due", r"total amount due", r"मिनिमम due", r"minimum due"):
        return "full_due"
    if _has(t, r"lounge", r"लाउंज"):
        return "lounge"
    if _has(t, r"international|abroad|विदेश|इंटरनेशनल"):
        return "international"
    if _has(t, r"annual fee|annual charge|joining|एनुअल|fee|फीस|charged|\bcharges\b|चार्ज"):
        return "fee"
    if _has(t, r"made a payment|paid yesterday|payment kiya|payment किया|पेमेंट किया|not changed|कम नहीं"):
        return "payment_posting"
    if _has(t, r"minimum|मिनिमम"):
        return "full_due"
    if _has(t, r"statement|स्टेटमेंट|bill date|previous bill|पिछला बिल"):
        return "statement"
    if _has(t, r"limit|लिमिट"):
        return "limit"
    if _has(t, r"due date|payment date|last date|कब तक|लास्ट डेट|ड्यू डेट|when (is )?(the )?payment"):
        return "due"
    if _has(t, r"how much (do i|to) pay|this month|इस महीने|कितना payment|कितना पेमेंट"):
        return "pay_this_month"
    if _has(t, r"which card|variant|type"):
        return "variant"
    return "outstanding"


def _dc_aspect(t: str) -> str:
    if _has(t, r"declin|डिक्लाइन|decline"):
        return "declined"
    if _has(t, r"international|abroad|विदेश|इंटरनेशनल"):
        return "international"
    if _has(t, r"connected|linked|लिंक|which debit card"):
        return "variant"
    return "controls"


def _summary_aspect(t: str) -> str:
    if _has(t, r"coming up|next seven days|next \d+ days|अगले (सात|साथ|\d+)|upcoming|आने वाल|\baane wal"):
        return "upcoming"
    if _has(t, r"highest|सबसे ज्यादा"):
        return "highest"
    if _has(t, r"inactive|forgotten|पुराना|याद नहीं"):
        return "inactive"
    if _has(t, r"total deposits|outstanding loans|deposits and|अलग-अलग"):
        return "totals"
    if _has(t, r"across|कुल मिलाकर|savings accounts and fd|savings accounts और fd"):
        return "totals"
    return "products"


def _acct_aspect(t: str) -> str:
    if _has(t, r"available balance|available.*lower|कम दिखा"):
        return "available_vs_ledger"
    if _has(t, r"debit card.*(connected|linked)|कौन सा debit card|which debit card"):
        return "debit_card"
    if _has(t, r"charged|charge|कटा|deducted|will i be charged|लगेगा|pending charge"):
        return "charge"
    if _has(t, r"maintain|minimum balance|मिनिमम बैलेंस|मेंटेन"):
        return "min_balance"
    if _has(t, r"benefit|फायदे|बेनिफिट|variant|वैरिएंट"):
        return "benefits"
    if _has(t, r"salary account|सैलरी अकाउंट"):
        return "salary_account"
    if _has(t, r"don'?t use|use nahi|use नहीं|anymore"):
        return "unused"
    return "benefits"
