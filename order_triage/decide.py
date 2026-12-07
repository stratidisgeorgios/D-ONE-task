"""The README's decision rules, as one pure function (no I/O, no lookups).

- not an order                                   -> not_order
- customer not verified                          -> blocked
- order with problems (no products, a line not matched, a quantity not
  stated, a product requested twice, or an extra non-order request) -> follow_up
- otherwise                                      -> ready
"""

from .models import Classification, CustomerMatch, Line


def decide(
    classification: Classification,
    customer: CustomerMatch | None,
    lines: list[Line] | None,
) -> tuple[str, str]:
    """Return (decision, reason)."""
    if not classification.is_order:
        return "not_order", f"Classified as {classification.category}; customer and products were not looked up."
    if customer is None or not customer.verified:
        return "blocked", _blocked_reason(customer)

    problems = []
    lines = lines or []
    if not lines:
        problems.append("no products were recognised")
    for number, line in enumerate(lines, 1):
        issues = []
        if line.match_status != "matched":
            issues.append(f"product {line.match_status.replace('_', ' ')}")
        if line.item.quantity_status != "stated":
            issues.append(f"quantity {line.item.quantity_status}")
        if issues:
            label = line.product_code or line.item.code or line.item.name or "unrecognised item"
            problems.append(f"line {number} ({label}): {', '.join(issues)}")
    codes = [line.product_code for line in lines if line.product_code]
    for code in sorted({c for c in codes if codes.count(c) > 1}):
        problems.append(f"{code} is requested more than once")
    if classification.other_requests:
        problems.append("the email also contains: " + ", ".join(classification.other_requests))

    if problems:
        return "follow_up", _sentence("; ".join(problems))
    account = customer.customer.account_id if customer.customer else None
    by = {"account_id": "account ID", "phone": "phone", "email": "sender email"}.get(customer.matched_by, "")
    return "ready", (
        f"Customer {account} verified by {by}; "
        f"{len(lines)} of {len(lines)} lines matched to active variants with quantities."
    )


def _blocked_reason(customer: CustomerMatch | None) -> str:
    if customer is None:
        return "No customer lookup result."
    record = customer.customer
    if customer.status == "inactive":
        return f"Customer record {record.record_id} ({record.account_id}) is inactive; products were not extracted."
    if customer.status == "no_account_id":
        return f"Customer record {record.record_id} has no account ID; products were not extracted."
    trail = ", ".join(f"{step.by} -> {' / '.join(step.record_ids) or 'no record'}" for step in customer.lookup)
    if customer.status == "conflict":
        return f"The identifiers point to different customers ({trail}); not guessing."
    if customer.status == "ambiguous":
        return f"An identifier matches several customer records and none is unique ({trail})."
    quoted = f" (quoted account ID {', '.join(customer.quoted_ids)})" if customer.quoted_ids else ""
    return f"No customer record matches the email's identifiers{quoted}."


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:] + "."
