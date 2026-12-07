"""Find the requested products, with their own size, colour and quantity, in an email body.

Rule-based, deterministic (PLAN.md §6.4-6.5):

1. `order_text` blanks out the signature, a leading greeting and delivery
   clauses ("Merci de livrer à ...", "Lieferung an ...") so their numbers can't
   be read as quantities. Blanking keeps the length, so positions stay valid.
2. The text is split into *segments* at sentence ends, ";", line breaks and the
   words and / as well as / und / sowie / et / ainsi que / e / ed / nonché.
3. Each segment is split at commas into *pieces*. A piece can hold an *anchor*:
   a product code (full "SCK1024-M-BLK" or partial "SCK1024"), a catalogue
   product name, or a generic word such as "socks", "chaussette" or
   "Kniestrümpfe".
4. An anchored piece starts an item. Pieces without an anchor belong to the item
   before them (", taille S, rouges, en 8 exemplaires"), or to the first item if
   they come first. A segment with no anchor but with a size, colour or quantity
   becomes an *unrecognised* item, so an unknown product is never dropped.
5. Inside each item the code/name text, account IDs and phone numbers are
   blanked, then size, colour and quantity are read from what is left. A
   quantity is only ever read from its own item's text.
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Sequence

from .models import RequestedItem
from .text import ACCOUNT_ID, find_phone_tokens, fold

# ---------------------------------------------------------------- vocabulary
# All patterns run on folded text (lowercase, no accents; see text.fold).

_SIGNATURE = re.compile(
    r"^[ \t]*(?:best regards|kind regards|regards|sincerely|cheers"
    r"|mit freundlichen gru(?:ß|ss)en|freundliche gru(?:ß|ss)e|viele gru(?:ß|ss)e"
    r"|beste gru(?:ß|ss)e|liebe gru(?:ß|ss)e"
    r"|cordialement|bien a vous|salutations|cordiali saluti|distinti saluti|saluti)\b",
    re.MULTILINE,
)
# Greeting at the very start, up to its comma: "Bonjour,", "Dear Sir or Madam,".
_GREETING = re.compile(
    r"^\s*(?:bonjour|bonsoir|guten tag|guten morgen|hallo|buongiorno|buonasera|salve|hello|hi|dear)"
    r"(?:[ \t]+[^\s,!]+){0,3}[ \t]*[,!]"
)
_DELIVERY = re.compile(
    r"\b(?:deliver(?:ed)? to|delivery (?:to|address)|ship(?:ped)? to|livrer a|livraison a"
    r"|adresse de livraison|lieferung an|liefern an|lieferadresse|consegna a|consegnare a"
    r"|spedire a|indirizzo di consegna)\b"
)
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)|\n")
_HARD_BREAK = re.compile(r"[.!?](?=\s|$)|[;\n]|\b(?:and|as well as|und|sowie|et|ainsi que|e|ed|nonche)\b")

_CODE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{3}\d{4})((?:-[A-Za-z]{1,3}){0,2})(?![A-Za-z0-9])")
_GENERIC = re.compile(
    r"\b(?:socks?|stockings?|tights|chaussettes?|collants?|calze|calzini|calzettoni)\b"
    r"|\b\w*(?:socken|strumpfe|strumpf|strumpfhose)\b"
)

SIZES = ("XS", "S", "M", "L", "XL")
# A size needs a size word in front of it: "taille S", "Größe L", "size XS", "taglia M".
# Values that are not catalogue sizes ("XXL", "39", "39-42") are kept so the item is
# reported as not found instead of being matched without a size.
# A second size joined by "/", "or", "ou", "oder" or "o" ("M/L") is captured too.
_SIZE = re.compile(
    r"(?:\b(?:taille|size|grosse|große|groesse|taglia|misura)\b|\bgr\.)\s*:?\s*"
    r"(x{0,2}s|m|x{0,2}l|\dxl|\d{1,2}(?:[/-]\d{1,2})?)\b"
    r"(?:\s*(?:/|\bor\b|\bou\b|\boder\b|\bo\b)\s*(xs|s|m|l|xl)\b)?"
)
# Navy first, so "bleu marine" / "navy blue" are not read as Blue.
_COLOUR_WORDS = {
    "Navy": r"navy(?:[ -]blue)?|bleu[ -]marine|blu[ -](?:navy|marino)|marineblau(?:e|en|er|es)?|marine",
    "Black": r"black|schwarz(?:e|en|er|es)?|noir(?:e|s|es)?|ner(?:o|a|i|e)",
    "White": r"white|wei(?:ss|ß)(?:e|en|er|es)?|blanc(?:he|s|hes)?|bianc(?:o|a|hi|he)",
    "Grey": r"gr[ae]y|grau(?:e|en|er|es)?|gris(?:e|es)?|grigi(?:o|a|e)?",
    "Beige": r"beiges?",
    "Red": r"red|rot(?:e|en|er|es)?|rouges?|ross(?:o|a|i|e)",
    "Blue": r"blue|blau(?:e|en|er|es)?|bleu(?:e|s|es)?|blu",
    "Green": r"green|grun(?:e|en|er|es)?|vert(?:e|s|es)?|verd(?:e|i)",
}
_COLOUR = re.compile("|".join(rf"\b(?P<{c}>{p})\b" for c, p in _COLOUR_WORDS.items()))

_UNIT = (
    r"(?:pairs?|paires?|paio|paia|paar(?:e)?|pieces?|pezz[oi]|stuck|stk|pcs"
    r"|exemplaires?|exemplar(?:e|en)?|esemplar[ei]|units?|unites?|einheit(?:en)?"
    r"|packs?|packung(?:en)?|confezion[ei])"
)
_DOZEN = r"(?:dozens?|dutzend|douzaines?|dozzin[ae])"
# Number words count only directly before a unit or dozen word ("zwei Paar", "ein Dutzend").
NUMBER_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "ein": 1, "eine": 1, "einen": 1, "einem": 1, "zwei": 2, "drei": 3, "vier": 4, "funf": 5,
    "sechs": 6, "sieben": 7, "acht": 8, "neun": 9, "zehn": 10, "elf": 11, "zwolf": 12,
    "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "sept": 7,
    "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12,
    "uno": 1, "una": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6,
    "sette": 7, "otto": 8, "nove": 9, "dieci": 10, "undici": 11, "dodici": 12,
}
_NUMBER = r"(?:\d+|" + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True)) + ")"
# "4 paires", "10 Stück", "zwei Paar"; not "a unit price" or "une pièce jointe" (an attachment).
_QTY_UNIT = re.compile(rf"(?<![\w.,])({_NUMBER})\s*({_UNIT})\b(?!\s*(?:price|prix|preis|prezzo|jointes?))")
_QTY_DOZEN = re.compile(rf"(?<![\w.,])({_NUMBER})\s+{_DOZEN}\b")  # "ein Dutzend", "2 dozen"
_QTY_TIMES = re.compile(r"(?<![\w.,])(\d+)\s*[x×](?!\w)|(?<!\w)[x×]\s*(\d+)(?![\w.,]?\d)")  # "3x", "x 3"
_QTY_LABEL = re.compile(r"\b(?:qty|quantity|quantite|quantita|menge|anzahl|stuckzahl)\s*[:=]?\s*(\d+)")
# Fallback: a bare 1-3 digit number before the product in the same piece ("7 blaue Argyle-...").
_BARE_INT = re.compile(r"(?<![\w.,:/-])(\d{1,3})(?![\w:/-]|[.,]\d)")


# ---------------------------------------------------------------- public API

def order_text(body: str) -> str:
    """The body with signature, leading greeting and delivery clauses blanked (same length)."""
    folded = fold(body)
    cuts = []
    signature = _SIGNATURE.search(folded)
    if signature:
        cuts.append((signature.start(), len(body)))
    greeting = _GREETING.match(folded)
    if greeting:
        cuts.append(greeting.span())
    for delivery in _DELIVERY.finditer(folded):
        end = _SENTENCE_END.search(folded, delivery.end())
        cuts.append((delivery.start(), end.start() if end else len(body)))
    return _blank(body, cuts)


def extract_items(body: str, product_names: Sequence[str], family_prefixes: Sequence[str]) -> list[RequestedItem]:
    """Every product request in `body`, in the order written."""
    text = order_text(body)
    folded = fold(text)
    names = _name_patterns(tuple(product_names))
    prefixes = frozenset(p.upper() for p in family_prefixes)
    identifiers = [m.span() for m in ACCOUNT_ID.finditer(text)] + find_phone_tokens(text)
    work = _blank(folded, identifiers)  # account IDs / phone numbers can never be quantities

    items = []
    for seg_start, seg_end in _segments(folded):
        for draft in _drafts(text, work, seg_start, seg_end, names, prefixes):
            items.append(_build_item(text, work, draft))
    return items


def mentions_product(text: str, product_names: Sequence[str], family_prefixes: Sequence[str]) -> bool:
    """True when `text` contains a product code with a catalogue prefix or a catalogue product name."""
    prefixes = {p.upper() for p in family_prefixes}
    if any(m.group(1)[:3].upper() in prefixes for m in _CODE.finditer(text)):
        return True
    folded = fold(text)
    return any(pattern.search(folded) for _, pattern in _name_patterns(tuple(product_names)))


# ---------------------------------------------------------------- segments, pieces, anchors

@dataclass
class _Anchor:
    start: int
    end: int
    kind: str  # "code" | "name" | "generic"
    value: str  # upper-cased code, catalogue name, or the generic word


@dataclass
class _Draft:
    start: int  # item text span
    end: int
    piece_start: int  # start of the piece holding the main anchor (for bare numbers)
    anchors: list[_Anchor]  # main anchor first; empty for an unrecognised item


@lru_cache(maxsize=16)
def _name_patterns(names: tuple[str, ...]) -> tuple[tuple[str, re.Pattern], ...]:
    """One regex per catalogue name, longest first; spaces, '-', '_' and '/' are interchangeable."""
    patterns = []
    for name in sorted(set(names), key=len, reverse=True):
        tokens = re.split(r"[\s\-_/]+", fold(name).strip())
        patterns.append((name, re.compile(r"\b" + r"[\s\-_/]+".join(map(re.escape, tokens)) + r"\b")))
    return tuple(patterns)


def _segments(folded: str) -> list[tuple[int, int]]:
    spans, start = [], 0
    for brk in _HARD_BREAK.finditer(folded):
        spans.append((start, brk.start()))
        start = brk.end()
    spans.append((start, len(folded)))
    return [(s, e) for s, e in spans if folded[s:e].strip(" \t,:;")]


def _pieces(folded: str, start: int, end: int) -> list[tuple[int, int]]:
    spans, piece_start = [], start
    for i in range(start, end + 1):
        if i == end or folded[i] == ",":
            if folded[piece_start:i].strip():
                spans.append((piece_start, i))
            piece_start = i + 1
    return spans


def _find_anchors(text, work, start, end, names, prefixes) -> list[_Anchor]:
    anchors = [
        _Anchor(m.start(), m.end(), "code", m.group(0).upper())
        for m in _CODE.finditer(text, start, end)
        if m.group(1)[:3].upper() in prefixes
    ]
    for name, pattern in names:
        for m in pattern.finditer(work, start, end):
            if not any(m.start() < a.end and a.start < m.end() for a in anchors):
                anchors.append(_Anchor(m.start(), m.end(), "name", name))
    for m in _GENERIC.finditer(work, start, end):
        if not any(m.start() < a.end and a.start < m.end() for a in anchors):
            anchors.append(_Anchor(m.start(), m.end(), "generic", m.group()))
    return sorted(anchors, key=lambda a: a.start)


def _anchor_groups(anchors: list[_Anchor]) -> list[list[_Anchor]]:
    """One group per item in a piece. Codes lead; a name next to a code describes that code."""
    codes = [a for a in anchors if a.kind == "code"]
    names = [a for a in anchors if a.kind == "name"]
    generics = [a for a in anchors if a.kind == "generic"]
    if codes:
        groups = [[c] for c in codes]
        for name in names:  # attach each name to the nearest code
            nearest = min(groups, key=lambda g: max(name.start - g[0].end, g[0].start - name.end, 0))
            nearest.append(name)
        return groups
    if names:
        return [[n] for n in names]
    return [generics[:1]] if generics else []


def _drafts(text, work, seg_start, seg_end, names, prefixes) -> list[_Draft]:
    drafts: list[_Draft] = []
    leading: list[tuple[int, int]] = []
    for p_start, p_end in _pieces(work, seg_start, seg_end):
        groups = _anchor_groups(_find_anchors(text, work, p_start, p_end, names, prefixes))
        if not groups:
            if drafts:
                drafts[-1].end = p_end  # attributes for the item before
            else:
                leading.append((p_start, p_end))
            continue
        start = p_start
        for i, group in enumerate(groups):  # several items in one piece: split after each group
            end = p_end if i == len(groups) - 1 else max(a.end for a in group)
            drafts.append(_Draft(start, end, start, group))
            start = end
    if drafts and leading:
        drafts[0].start = leading[0][0]
    elif leading and _has_attributes(text, work, leading[0][0], leading[-1][1]):
        drafts.append(_Draft(leading[0][0], leading[-1][1], leading[0][0], []))
    return drafts


# ---------------------------------------------------------------- attributes

def _build_item(text: str, work: str, draft: _Draft) -> RequestedItem:
    s, e = draft.start, draft.end
    main = draft.anchors[0] if draft.anchors else None
    code = next((a.value for a in draft.anchors if a.kind == "code"), None)
    name = next((a.value for a in draft.anchors if a.kind == "name"), None)
    # Hide the code and name text so "Schwarz M", "3er", "20 DEN" or "1024" can't be misread.
    work = _blank(work, [(a.start, a.end) for a in draft.anchors if a.kind != "generic"])

    sizes = list(_SIZE.finditer(work, s, e))
    size_values = list(dict.fromkeys(v.upper() for m in sizes for v in m.groups() if v))
    work = _blank(work, [m.span() for m in sizes])
    colours = list(dict.fromkeys(m.lastgroup for m in _COLOUR.finditer(work, s, e)))

    values = _explicit_quantities(text, work, s, e)
    if not values and main is not None:
        bare = _BARE_INT.finditer(work, draft.piece_start, main.start)
        values = [_signed(text, m.start(1), int(m.group(1))) for m in bare]
    values = list(dict.fromkeys(values))
    if not values:
        status = "missing"
    elif len(values) > 1:
        status = "conflicting"
    else:
        status = "stated" if values[0] >= 1 else "invalid"

    size = size_values[0] if len(size_values) == 1 and size_values[0] in SIZES else None
    return RequestedItem(
        text=" ".join(text[s:e].split()).strip(" ,;:"),
        code=code,
        name=name,
        generic=main is not None and main.kind == "generic",
        size=size,
        size_raw=size_values[0] if len(size_values) == 1 and size is None else None,
        size_conflict=len(size_values) > 1,
        colour=colours[0] if len(colours) == 1 else None,
        colour_conflict=len(colours) > 1,
        quantity=values[0] if status == "stated" else None,
        quantity_status=status,
        quantity_values=tuple(values),
    )


def _explicit_quantities(text: str, work: str, start: int, end: int) -> list[int]:
    """Quantities written with a unit, a dozen word, "x" or a label, in reading order."""
    found: list[tuple[int, int]] = []
    for m in _QTY_UNIT.finditer(work, start, end):
        if _is_ein_paar(text, m):  # German "ein paar" (lowercase) means "a few", not "one pair"
            continue
        found.append((m.start(1), _signed(text, m.start(1), _number(m.group(1)))))
    for m in _QTY_DOZEN.finditer(work, start, end):
        found.append((m.start(1), _signed(text, m.start(1), _number(m.group(1)) * 12)))
    for m in _QTY_TIMES.finditer(work, start, end):
        group = 1 if m.group(1) is not None else 2
        found.append((m.start(group), _signed(text, m.start(group), int(m.group(group)))))
    for m in _QTY_LABEL.finditer(work, start, end):
        found.append((m.start(1), int(m.group(1))))
    return [value for _, value in sorted(found)]


def _has_attributes(text: str, work: str, start: int, end: int) -> bool:
    """Does this text say something about an item (size, colour or quantity)?"""
    return bool(
        _SIZE.search(work, start, end)
        or _COLOUR.search(work, start, end)
        or _explicit_quantities(text, work, start, end)
    )


def _number(token: str) -> int:
    return int(token) if token.isdigit() else NUMBER_WORDS[token]


def _signed(text: str, start: int, value: int) -> int:
    """Make the value negative when it is written with a leading minus ("-2 paires")."""
    if start > 0 and text[start - 1] in "-−" and (start == 1 or not text[start - 2].isalnum()):
        return -value
    return value


def _is_ein_paar(text: str, match: re.Match) -> bool:
    return match.group(1) in ("ein", "eine") and text[match.start(2):match.end(2)] == "paar"


def _blank(text: str, spans) -> str:
    """Replace the characters in `spans` with spaces (line breaks are kept)."""
    chars = list(text)
    for start, end in spans:
        for i in range(start, end):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)
