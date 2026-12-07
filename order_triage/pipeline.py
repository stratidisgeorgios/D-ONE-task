"""Run the stages in the README's flowchart order and build the JSON result (PLAN.md §5).

    read_msg -> classify -> (not an order: stop) -> identify_customer
             -> (not verified: stop) -> extract_items -> match_item -> decide

Any exception becomes an explicit "error" result naming the stage that failed;
an error result never carries a business decision. `lines` is null when the
extraction stage did not run and [] when it ran and found nothing.
"""

from pathlib import Path

from .classify import classify
from .customer import identify_customer
from .decide import decide
from .erp import Erp
from .extract import extract_items
from .match import match_item
from .models import Classification, CustomerMatch, Email, Line
from .msg_reader import read_msg


def process_file(path: Path, erp: Erp) -> dict:
    """Read a .msg file and process it. `source` (the filename) is added only for display."""
    path = Path(path)
    try:
        email = read_msg(path)
    except Exception as exc:  # MsgParseError, or anything unexpected while reading
        result = error_result("parse", exc)
    else:
        result = process_email(email, erp)
    return {"source": path.name, **result}


def process_email(email: Email, erp: Erp) -> dict:
    stage = "classify"
    classification: Classification | None = None
    customer: CustomerMatch | None = None
    try:
        classification = classify(email.subject, email.body, erp.product_names, erp.family_prefixes)
        if not classification.is_order:
            stage = "decide"
            return _result(classification, None, None, *decide(classification, None, None))

        stage = "customer_lookup"
        customer = identify_customer(email, erp)
        if not customer.verified:
            stage = "decide"
            return _result(classification, customer, None, *decide(classification, customer, None))

        stage = "extract"
        items = extract_items(email.body, erp.product_names, erp.family_prefixes)
        stage = "match"
        lines = [match_item(item, erp) for item in items]
        stage = "decide"
        return _result(classification, customer, lines, *decide(classification, customer, lines))
    except Exception as exc:  # a technical failure inside a stage
        return error_result(stage, exc, classification, customer)


def error_result(stage: str, exc: Exception, classification=None, customer=None) -> dict:
    return {
        "category": classification.category if classification else None,
        "other_requests": list(classification.other_requests) if classification else [],
        "customer": customer_json(customer) if customer else None,
        "lines": None,
        "decision": "error",
        "reason": f"Technical failure in stage '{stage}'; nothing was decided.",
        "error": {"stage": stage, "type": type(exc).__name__, "message": str(exc)},
    }


def _result(classification, customer, lines, decision: str, reason: str) -> dict:
    return {
        "category": classification.category,
        "other_requests": list(classification.other_requests),
        "customer": customer_json(customer) if customer else None,
        "lines": [line_json(line) for line in lines] if lines is not None else None,
        "decision": decision,
        "reason": reason,
        "error": None,
    }


def customer_json(match: CustomerMatch) -> dict:
    record = match.customer
    shows_account = match.status in ("verified", "inactive")
    shows_record = match.status in ("verified", "inactive", "no_account_id")
    return {
        "status": match.status,
        "verified": match.verified,
        "account_id": record.account_id if record and shows_account else None,
        "record_id": record.record_id if record and shows_record else None,
        "matched_by": match.matched_by if shows_record else None,
        "quoted_account_ids": list(match.quoted_ids),
        "lookup": [{"by": step.by, "record_ids": list(step.record_ids)} for step in match.lookup],
    }


def line_json(line: Line) -> dict:
    item = line.item
    notes = [line.note, _quantity_note(item.quantity_status, item.quantity_values)]
    return {
        "requested_text": item.text,
        "requested_code": item.code,
        "product_code": line.product_code,
        "match_status": line.match_status,
        "matched_by": line.matched_by,
        "candidates": list(line.candidates),
        "quantity": item.quantity if item.quantity_status == "stated" else None,
        "quantity_status": item.quantity_status,
        "note": " ".join(n for n in notes if n) or None,
    }


def _quantity_note(status: str, values: tuple[int, ...]) -> str | None:
    if status == "invalid":
        return f"Quantity {values[0]} is not a positive number."
    if status == "conflicting":
        return "Several different quantities are stated: " + ", ".join(map(str, values)) + "."
    return None
