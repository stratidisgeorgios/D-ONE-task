"""Identify the customer: quoted account ID, then phone, then sender email.

Rules (PLAN.md §6.2):
1. For each identifier present in the email, in that order, collect every
   matching ERP record, active or not.
2. The chosen record is the first identifier's match when it is exactly one
   record. If no identifier gives exactly one: "ambiguous" when some identifier
   matched several records, otherwise "not_found".
3. The chosen record must be active ("inactive") and have an account ID
   ("no_account_id").
4. If another identifier matches exactly one *different* record, the
   identifiers disagree: "conflict" (decision D3). An identifier that matches
   nobody (e.g. an unknown sender) is not a conflict.
5. Otherwise "verified". Only "verified" lets the order continue.
"""

from .erp import Erp
from .models import Customer, CustomerMatch, Email, LookupStep
from .text import ACCOUNT_ID, find_phone_tokens


def find_account_ids(text: str) -> list[str]:
    """Distinct account IDs written in `text`, normalised to "CLT" + 5 digits."""
    found: list[str] = []
    for match in ACCOUNT_ID.finditer(text):
        account_id = "CLT" + match.group(1)
        if account_id not in found:
            found.append(account_id)
    return found


def find_phone_numbers(text: str) -> list[str]:
    """Distinct phone-like tokens in `text` (at least 8 digits, one line, not a date)."""
    found: list[str] = []
    for start, end in find_phone_tokens(text):
        token = text[start:end].strip()
        if token not in found:
            found.append(token)
    return found


def identify_customer(email: Email, erp: Erp) -> CustomerMatch:
    quoted = tuple(find_account_ids(email.subject + "\n" + email.body))
    phones = find_phone_numbers(email.body)

    steps: list[tuple[str, list[Customer]]] = []
    if quoted:
        steps.append(("account_id", _distinct(c for i in quoted for c in erp.by_account_id(i))))
    if phones:
        steps.append(("phone", _distinct(c for p in phones for c in erp.by_phone(p))))
    if email.sender:
        steps.append(("email", erp.by_email(email.sender)))
    lookup = tuple(LookupStep(by, tuple(c.record_id for c in records)) for by, records in steps)

    chosen_by, chosen = next(((by, records[0]) for by, records in steps if len(records) == 1), (None, None))
    if chosen is None:
        status = "ambiguous" if any(len(records) > 1 for _, records in steps) else "not_found"
    elif not chosen.is_active:
        status = "inactive"
    elif not chosen.account_id:
        status = "no_account_id"
    elif any(len(records) == 1 and records[0].record_id != chosen.record_id for _, records in steps):
        status = "conflict"
    else:
        status = "verified"
    return CustomerMatch(status=status, customer=chosen, matched_by=chosen_by, quoted_ids=quoted, lookup=lookup)


def _distinct(customers) -> list[Customer]:
    """Remove repeated records (one record found through two quoted values) keeping order."""
    seen: dict[str, Customer] = {}
    for customer in customers:
        seen.setdefault(customer.record_id, customer)
    return list(seen.values())
