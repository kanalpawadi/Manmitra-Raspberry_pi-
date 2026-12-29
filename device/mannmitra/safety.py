"""Fast local checks that do not depend on the AI: emergency phrases and yes/no answers."""
from __future__ import annotations

import re

# Phrases that trigger an alert immediately, even if the AI is unreachable.
# Kept strict on purpose: "help me with maths" must NOT raise an alert.
_EMERGENCY_PATTERNS = [
    # English
    r"\bemergency\b",
    r"\bsave me\b",
    r"\bi(?: am|'m) in danger\b",
    r"\bhelp\W+help\b",
    r"\bmann ?mitra,? help\b",
    r"\b(call|alert|inform|message) my (guardian|trusted contact|parents?|mom|dad|mother|father)\b",
    r"\bsend (an )?alert\b",
    r"\bi need help (right )?now\b",
    # Hindi
    r"बचाओ",
    r"मुझे बचा",
    r"खतरे में",
    r"इमरजेंसी",
    r"इमर्जन्सी",
    r"\bbachao\b",
    # Marathi
    r"वाचवा",
    r"मला वाचव",
    r"धोक्यात",
    r"आपत्काल",
]
_EMERGENCY_RE = re.compile("|".join(_EMERGENCY_PATTERNS), re.IGNORECASE)

_YES = {
    "yes", "yeah", "yep", "yup", "ok", "okay", "sure", "please", "share", "send",
    "haan", "han", "ha", "haa", "ho", "hoy", "ji", "theek", "thik",
    "हाँ", "हां", "हा", "हो", "होय", "जी", "ठीक", "बरोबर", "भेजो", "पाठव", "पाठवा",
}
_NO = {
    "no", "nope", "nah", "don't", "dont", "not", "never", "stop", "cancel",
    "nahi", "nahin", "nako", "mat",
    "नहीं", "नही", "ना", "नाही", "नको", "मत",
}


def is_emergency(text: str) -> bool:
    return bool(_EMERGENCY_RE.search(text or ""))


def parse_yes_no(text: str) -> bool | None:
    """Return True for yes, False for no, None if unclear. "No" wins if both appear."""
    # Split on spaces/punctuation only: \w does not cover Devanagari vowel signs (ा, ँ ...).
    words = [w for w in re.split(r"[\s,.!?;:\"()।॥-]+", (text or "").lower()) if w]
    if any(w in _NO for w in words):
        return False
    if any(w in _YES for w in words):
        return True
    return None
