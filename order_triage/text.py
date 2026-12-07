"""Text helpers shared by the rule-based stages.

All keyword, name, size and colour rules run on *folded* text: lowercase and
without accents. `fold` keeps the text the same length, so a match found in the
folded text has exactly the same start/end positions in the original text.
That lets us report the original wording (``requested_text``) for every match.
"""

import re
import unicodedata

# Customer account IDs as customers write them: CLT24592, clt-24592, CLT 24592.
ACCOUNT_ID = re.compile(r"\bCLT[- ]?(\d{5})\b", re.IGNORECASE)

# A phone-like token on one line: digits with spaces, brackets, dots, slashes or
# hyphens, optionally starting with "+" or "(". Callers require >= 8 digits.
PHONE = re.compile(r"[+(]?\d[\d ()./-]{6,}\d")

# Dates look like phone tokens ("2026-10-14", "14.10.2026"); they are skipped.
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$|^\d{1,2}[./]\d{1,2}[./]\d{2,4}$")


def fold(text: str) -> str:
    """Lowercase and strip accents, one character in, one character out.

    "Größe" -> "große", "Pièces" -> "pieces", "Strümpfe" -> "strumpfe".
    """
    chars = []
    for ch in text:
        low = ch.lower()
        if len(low) != 1:  # e.g. "İ" lowercases to two characters; keep it as is
            low = ch
        chars.append(unicodedata.normalize("NFKD", low)[0])
    return "".join(chars)


def digits(text: str) -> str:
    """Only the digits of `text`."""
    return re.sub(r"\D", "", text)


def find_phone_tokens(text: str) -> list[tuple[int, int]]:
    """Spans of phone-like tokens (>= 8 digits, not a date), never crossing a line break."""
    spans = []
    for match in PHONE.finditer(text):
        token = match.group().strip()
        if len(digits(token)) >= 8 and not _DATE.match(token):
            spans.append((match.start(), match.end()))
    return spans
