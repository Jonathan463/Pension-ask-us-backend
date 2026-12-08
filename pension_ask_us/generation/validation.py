"""Typed numeric comparison; formatting equivalence does not establish claim support."""
from datetime import datetime
from decimal import Decimal
import re
import unicodedata
from ..generation_diagnostics import GenerationRejected

DATE = re.compile(r"\b(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2}(?:st|nd|rd|th)?\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{4})\b", re.I)
VALUE = r"(?:(?:\d{1,3}(?:[, ]\d{3})+|\d+)(?:\.\d+)?|\.\d+)"
NUMBER = re.compile(r"(?<![\w.])(?P<sign_before>[+-])?(?P<currency>£\s*|GBP\s*)?(?P<sign_after>[+-])?(?P<value>" + VALUE + r")(?P<unit>\s*(?:%|percent\b|per\s+cent\b|pounds?\b|months?\b|years?\b|weeks?\b|days?\b))?(?!\w|[.,]\d)", re.I)
UNITS = {"month": "months", "year": "years", "week": "weeks", "day": "days"}


def normalized(text):
    text = unicodedata.normalize("NFKC", text).replace("\u00a0", " ").replace("\u202f", " ")
    words = {word: str(index) for index, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
    text = re.sub(r"\b(" + "|".join(words) + r")(?=\s+(?:months?|years?|weeks?|days?|percent|per\s+cent)\b)",
                  lambda m: words[m.group().lower()], text, flags=re.I)
    text = re.sub(r"https?://\S+", " ", text)  # URL identifiers are not numerical evidence.
    text = re.sub(r"(?m)^\s*\d+[.)]\s+", "", text)  # Enumeration markers are not claims.
    return text


def quantities(text):
    text = normalized(text)
    found = set()
    def date_value(match):
        value = re.sub(r"(?<=\d)(?:st|nd|rd|th)\b", "", match.group(), flags=re.I)
        parsed = None
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d %B %Y", "%d %b %Y"):
            try:
                parsed = datetime.strptime(value, fmt).date()
                break
            except ValueError:
                continue
        if parsed is None:
            found.add(("invalid_date", value.lower()))
        else:
            found.add(("date", parsed.isoformat()))
            found.add(("number", Decimal(parsed.year)))
        return " " * len(match.group())
    text = DATE.sub(date_value, text)
    if re.search(r"\b\d+(?:\.\d+)?[eE][+-]?\d+\b", text):
        found.add(("invalid_number", "exponent"))
    for raw in re.findall(r"\d[\d,]*(?:\.\d+)?", text):
        if "," in raw.rstrip(",") and not re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", raw.rstrip(",")):
            found.add(("invalid_number", "format"))
    for match in NUMBER.finditer(text):
        value = Decimal(match.group("value").replace(",", "").replace(" ", ""))
        if match.group("sign_before") == "-" or match.group("sign_after") == "-":
            value = -value
        if match.group("sign_before") and match.group("sign_after"):
            found.add(("invalid_number", "sign"))
        unit = re.sub(r"\s+", "", (match.group("unit") or "").lower())
        if unit in ("%", "percent"):
            kind = "invalid_number" if match.group("currency") else "percentage"
        elif match.group("currency") or unit in ("pound", "pounds"):
            kind = "GBP"
        elif unit:
            kind = UNITS.get(unit.rstrip("s"), unit)
        else:
            kind = "number"
        found.add((kind, value))
    return found


def validate_numbers(answer: str, evidence: str, question: str = "") -> None:
    supported = quantities(evidence)
    # User-supplied amounts/durations may be restated; a suggested percentage is not proof of a rate.
    supported |= {q for q in quantities(question) if q[0] not in {"percentage", "invalid_date"}}
    supported |= {("number", value) for kind,value in supported if kind == "GBP"}
    claims = sorted(quantities(answer), key=lambda q: (0 if q[0] in {"date", "invalid_date"} else 1, q[0]))
    for kind,value in claims:
        if kind in {"invalid_date", "invalid_number"} or (kind,value) not in supported:
            reason = "unsupported_date" if kind in {"date", "invalid_date"} else "unsupported_number"
            raise GenerationRejected(reason, kind)
