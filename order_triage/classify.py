"""Classify an email as an order request or another type, using keyword rules (PLAN.md §6.3).

| order word | appointment / info word | names a product | category                                   |
|------------|-------------------------|-----------------|--------------------------------------------|
| yes        | no                      | any             | order_request                              |
| no         | yes                     | any             | appointment_request / product_information_request |
| yes        | yes                     | yes             | order_request + other_requests (never ready) |
| yes        | yes                     | no              | the non-order category                     |
| no         | no                      | yes             | order_request (a bare product list)        |
| no         | no                      | no              | other                                      |

"Names a product" means a product code with a catalogue prefix or a full
catalogue product name. A meeting request that only mentions "a future order"
therefore stays a non-order. Price and availability words are deliberately not
information signals: real orders use them too.
"""

import re
from typing import Sequence

from .extract import mentions_product
from .models import Classification
from .text import fold

ORDER = re.compile(
    r"\b(?:command(?:e|es|er|ons|ez)|bestell\w*|ordin(?:e|i|are|o|iamo)|ordinazion[ei]"
    r"|order(?:s|ed|ing)?|purchase)\b"
)
APPOINTMENT = re.compile(
    r"\b(?:rendez[\s-]*vous|rdv|reunion|termin(?:e|en|s|anfrage\w*|vereinbarung\w*|wunsch\w*)?"
    r"|besprechung|appuntament[oi]|riunione|incontro|appointment|meeting)\b"
)
INFORMATION = re.compile(r"\b(?:informazion[ei]|information(?:s|en)?|renseignements?|auskunft)\b")

NON_ORDER = (("appointment_request", APPOINTMENT), ("product_information_request", INFORMATION))


def classify(subject: str, body: str, product_names: Sequence[str], family_prefixes: Sequence[str]) -> Classification:
    text = subject + "\n" + body
    folded = fold(text)
    has_order_word = bool(ORDER.search(folded))
    others = tuple(category for category, pattern in NON_ORDER if pattern.search(folded))

    if has_order_word and not others:
        return Classification("order_request")
    if others and not has_order_word:
        return Classification(others[0])
    names_product = mentions_product(text, product_names, family_prefixes)
    if has_order_word:  # and others: a mixed email
        return Classification("order_request", others) if names_product else Classification(others[0])
    return Classification("order_request") if names_product else Classification("other")
