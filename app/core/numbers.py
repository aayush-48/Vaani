"""Speech normalisation: Indian-system number words in English and Hindi, rupee amounts,
percentages, dates and digit-by-digit masked numbers.

Display text keeps digits (₹2,46,493). `speakify` converts it to what the TTS should
say, so amounts are never mis-read ("Rs." never reaches the TTS, avoiding the pause
heard in the reference recording).
"""
from __future__ import annotations

import re
from datetime import date

EN_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
           "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
EN_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]

HI_0_99 = (
    "शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस "
    "बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस "
    "पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस छियालीस "
    "सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ "
    "इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर "
    "पचहत्तर छिहत्तर सतहत्तर अठहत्तर उन्यासी अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी "
    "अट्ठासी नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे"
).split()
assert len(HI_0_99) == 100

EN_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
             "October", "November", "December"]
HI_MONTHS = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
EN_ORD = {1: "first", 2: "second", 3: "third", 5: "fifth", 8: "eighth", 9: "ninth", 12: "twelfth"}


def _en_below_100(n: int) -> str:
    if n < 20:
        return EN_ONES[n]
    t, o = divmod(n, 10)
    return EN_TENS[t] + ("-" + EN_ONES[o] if o else "")


def _en_below_1000(n: int) -> str:
    h, r = divmod(n, 100)
    parts = []
    if h:
        parts.append(EN_ONES[h] + " hundred")
    if r:
        parts.append(_en_below_100(r))
    return " ".join(parts) if parts else "zero"


def words_en(n: int) -> str:
    """Indian system: 2,46,493 -> two lakh forty-six thousand four hundred ninety-three."""
    if n < 0:
        return "minus " + words_en(-n)
    if n == 0:
        return "zero"
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    parts = []
    if crore:
        parts.append(words_en(crore) + " crore")
    if lakh:
        parts.append(_en_below_100(lakh) + " lakh")
    if thousand:
        parts.append(_en_below_100(thousand) + " thousand")
    if n:
        parts.append(_en_below_1000(n))
    return " ".join(parts)


def words_hi(n: int) -> str:
    if n < 0:
        return "माइनस " + words_hi(-n)
    if n < 100:
        return HI_0_99[n]
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    hundred, n = divmod(n, 100)
    parts = []
    if crore:
        parts.append(words_hi(crore) + " करोड़")
    if lakh:
        parts.append(HI_0_99[lakh] + " लाख")
    if thousand:
        parts.append(HI_0_99[thousand] + " हज़ार")
    if hundred:
        parts.append(HI_0_99[hundred] + " सौ")
    if n:
        parts.append(HI_0_99[n])
    return " ".join(parts)


def words(n: int, lang: str) -> str:
    return words_hi(n) if lang == "hi" else words_en(n)


def digits_spoken(s: str, lang: str) -> str:
    table = HI_0_99[:10] if lang == "hi" else EN_ONES[:10]
    return " ".join(table[int(ch)] for ch in s if ch.isdigit())


def decimal_spoken(x: str, lang: str) -> str:
    whole, _, frac = x.partition(".")
    out = words(int(whole or 0), lang)
    frac = frac.rstrip("0")
    if frac:
        out += (" दशमलव " if lang == "hi" else " point ") + digits_spoken(frac, lang)
    return out


# ---------------------------------------------------------------------------
# display formatting
# ---------------------------------------------------------------------------

def inr(n: int | float | None) -> str:
    """₹ with Indian digit grouping: 246493 -> ₹2,46,493."""
    if n is None:
        return "-"
    n = int(round(n))
    sign = "-" if n < 0 else ""
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups + [tail])
    return f"{sign}₹{s}"


def fmt_date(d: str | date | None, lang: str) -> str:
    if not d:
        return "-"
    if isinstance(d, str):
        d = date.fromisoformat(d)
    months = HI_MONTHS if lang == "hi" else EN_MONTHS
    return f"{d.day} {months[d.month - 1]} {d.year}"


def fmt_rate(r: float | None) -> str:
    return "-" if r is None else f"{r:.2f}".rstrip("0").rstrip(".") + "%"


# ---------------------------------------------------------------------------
# speakify: display text -> TTS text
# ---------------------------------------------------------------------------

_RUPEE = re.compile(r"(?:₹|\bRs\.?\s?|\bINR\s?)\s*(\d[\d,]*(?:\.\d+)?)(\s*(?:lakh|lakhs|crore|crores|लाख|करोड़))?", re.I)
_PCT = re.compile(r"(\d+(?:\.\d+)?)\s?%")
_ENDING = re.compile(r"((?:ending(?: in| with)?|एंडिंग|अंत में|last four digits|XX|xx)\s*)(\d{2,6})", re.I)
_DATE_EN = re.compile(r"\b(\d{1,2}) (" + "|".join(EN_MONTHS) + r") (\d{4})\b")
_DATE_HI = re.compile(r"\b(\d{1,2}) (" + "|".join(HI_MONTHS) + r") (\d{4})\b")
_NUM = re.compile(r"(?<![\w.])(\d[\d,]*)(\.\d+)?(?![\w])")


def _year(y: int, lang: str) -> str:
    if lang == "hi":
        return words_hi(y)
    if 2000 <= y < 2010:
        return words_en(y)
    return _en_below_100(y // 100) + " " + _en_below_100(y % 100)


def _ordinal_en(n: int) -> str:
    w = words_en(n)
    if n in EN_ORD:
        return EN_ORD[n]
    if n % 10 in EN_ORD and n > 20 and n % 10 != 0:
        return _en_below_100(n - n % 10) + "-" + EN_ORD[n % 10]
    if w.endswith("y"):
        return w[:-1] + "ieth"
    return w + "th"


def speakify(text: str, lang: str) -> str:
    def rupee(m: re.Match) -> str:
        raw = m.group(1).replace(",", "")
        unit = (m.group(2) or "").strip()
        amount = decimal_spoken(raw, lang) if "." in raw else words(int(raw), lang)
        if unit:
            u = unit.lower()
            unit_w = ("लाख" if "lakh" in u or "लाख" in u else "करोड़") if lang == "hi" else ("lakh" if "lakh" in u or "लाख" in u else "crore")
            amount = f"{amount} {unit_w}"
        return f"{amount} {'रुपये' if lang == 'hi' else 'rupees'}"

    text = _RUPEE.sub(rupee, text)
    text = _PCT.sub(lambda m: decimal_spoken(m.group(1), lang) + (" प्रतिशत" if lang == "hi" else " percent"), text)
    text = _ENDING.sub(lambda m: ("" if m.group(1).lower() in ("xx",) else m.group(1)) + digits_spoken(m.group(2), lang), text)
    text = _DATE_EN.sub(lambda m: f"{_ordinal_en(int(m.group(1)))} {m.group(2)} {_year(int(m.group(3)), 'en')}", text)
    text = _DATE_HI.sub(lambda m: f"{words_hi(int(m.group(1)))} {m.group(2)} {_year(int(m.group(3)), 'hi')}", text)

    def num(m: re.Match) -> str:
        raw = m.group(1).replace(",", "")
        if m.group(2):
            return decimal_spoken(raw + m.group(2), lang)
        if len(raw) >= 7 and "," not in m.group(1):  # phone / account-like -> digits
            return digits_spoken(raw, lang)
        return words(int(raw), lang)

    text = _NUM.sub(num, text)
    text = text.replace("p.a.", "per annum" if lang != "hi" else "सालाना").replace("&", " and " if lang != "hi" else " और ")
    return re.sub(r"\s+", " ", text).strip()
