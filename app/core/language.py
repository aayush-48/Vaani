"""Per-turn language identification and the reply-language policy.

No language menu: every caller turn is classified as en / hi / hinglish from the
transcript (script + romanised-Hindi function words) plus the STT's own language
hint. The reply language then follows the caller with hysteresis, so a single
English loanword ("balance", "OK") never flips the conversation, which matches the
reference recording Rec3 (caller switches to Hindi, keeps mixing English words,
agent stays in Hindi).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
ARABIC = re.compile(r"[\u0600-\u06FF]")  # Whisper sometimes writes Hindi speech in Urdu script
LATIN = re.compile(r"[A-Za-z]")
TOKEN = re.compile(r"[A-Za-z\u0900-\u097F\u0600-\u06FF']+")

HINGLISH_MARKERS = set("""
hai hain ho hua hui hue tha thi kya kyu kyun kyon kab kaise kaisa kitna kitne kitni kaun kaunsa konsa kahan
mera meri mere mujhe mujhko maine humne hum hamara aap aapka aapki aapke apna apni apne tum tera
nahi nahin nai mat haan han ji theek thik accha acha achha bhi toh sirf abhi kal aaj parso
kar karo kardo karna karke kariye kijiye dijiye dijie batao bataiye bata batana chahiye chahie chahta chahti
raha rahi rahe sakta sakti sakte gaya gayi gaye wala wali wale ka ki ke se mein ko lekin magar aur
paisa paise rupaye rupay rupees_hi khata khatam band chalu kato kata kat katna hoga hogi diya diye liya liye
yeh ye woh wo isme usme iska uska bhai didi madam sahab zara thoda jaldi turant pehle baad
dono donon donoka donoki donokki batado bataye bataiye bataiyе dedo dijiye kardo kardijiye boliye bolo aayi aaya kate
""".split())
EN_ONLY_SHORT = {"ok", "okay", "yes", "no", "yeah", "yep", "nope", "sure", "thanks", "thank", "you", "please", "hello", "hi"}
LANG_REQUEST_HI = re.compile(r"(hindi\s*(me|mein|main|में)|हिंदी\s*में|in hindi|हिन्दी\s*में)", re.I)
LANG_REQUEST_EN = re.compile(r"(in english|english\s*(me|mein|main)|अंग्रेज़ी में|इंग्लिश में|speak english)", re.I)


@dataclass
class TurnLanguage:
    label: str            # en | hi | hinglish | unknown
    confidence: float
    devanagari_ratio: float
    hindi_markers: int
    tokens: int
    explicit_request: str | None = None


def detect(text: str, stt_hint: str | None = None) -> TurnLanguage:
    text = text or ""
    tokens = TOKEN.findall(text)
    n = len(tokens)
    letters = len(DEVANAGARI.findall(text)) + len(ARABIC.findall(text)) + len(LATIN.findall(text))
    dev = (len(DEVANAGARI.findall(text)) + len(ARABIC.findall(text))) / letters if letters else 0.0
    markers = sum(1 for t in tokens if t.lower() in HINGLISH_MARKERS)
    explicit = "hi" if LANG_REQUEST_HI.search(text) else "en" if LANG_REQUEST_EN.search(text) else None
    hint = (stt_hint or "").lower()
    hint_hi = hint.startswith("hi") or hint in ("hindi", "urdu", "ur")

    if n == 0:
        return TurnLanguage("unknown", 0.0, dev, 0, 0, explicit)
    if dev >= 0.5:
        return TurnLanguage("hi", min(1.0, 0.6 + dev / 2), dev, markers, n, explicit)
    if dev > 0.15:
        return TurnLanguage("hinglish", 0.7, dev, markers, n, explicit)
    ratio = markers / n
    if (markers >= 2 and ratio >= 0.2) or (markers >= 1 and n <= 4 and hint_hi):
        return TurnLanguage("hinglish", min(0.95, 0.55 + ratio), dev, markers, n, explicit)
    if hint_hi and markers >= 1:
        return TurnLanguage("hinglish", 0.6, dev, markers, n, explicit)
    return TurnLanguage("en", 0.9 if markers == 0 else 0.65, dev, markers, n, explicit)


@dataclass
class LanguagePolicy:
    """Holds the reply language for one call."""
    reply_lang: str = "en"          # en | hi
    locked: bool = False            # caller explicitly asked for a language
    switches: int = 0

    def update(self, tl: TurnLanguage) -> tuple[str, bool]:
        """Returns (reply_lang, switched_this_turn)."""
        before = self.reply_lang
        if tl.explicit_request:
            self.reply_lang, self.locked = tl.explicit_request, True
        elif not self.locked:
            if tl.label in ("hi", "hinglish"):
                strong = tl.label == "hi" or tl.hindi_markers >= 2 or tl.devanagari_ratio > 0.15
                if strong:
                    self.reply_lang = "hi"
            elif tl.label == "en":
                meaningful = [t for t in range(tl.tokens)]  # count only
                if len(meaningful) >= 3 and tl.hindi_markers == 0:
                    self.reply_lang = "en"
        switched = before != self.reply_lang
        self.switches += int(switched)
        return self.reply_lang, switched


def is_short_ack(text: str) -> bool:
    toks = [t.lower() for t in TOKEN.findall(text or "")]
    return 0 < len(toks) <= 3 and all(t in EN_ONLY_SHORT | {"haan", "han", "ji", "nahi", "theek", "accha"} for t in toks)
