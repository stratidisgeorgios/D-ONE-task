"""Decision rules (README R5) on plain objects: no parsing, no lookups."""

import pytest

from order_triage.decide import decide
from order_triage.models import Classification, Customer, CustomerMatch, Line, RequestedItem

ORDER = Classification("order_request")
BEATRICE = Customer("REC000026", "CLT24592", "beatrice.pesendorfer@hotmail.de", "+43 732 36783 777", True)
VERIFIED = CustomerMatch("verified", BEATRICE, "account_id", ("CLT24592",), ())


def line(code="SCK1024-M-BLK", status="matched", quantity=2, quantity_status="stated"):
    requested = RequestedItem(text="x", code=code, quantity=quantity, quantity_status=quantity_status)
    product_code = code if status in ("matched", "inactive") else None
    return Line(requested, status, product_code=product_code)


def test_ready_only_when_everything_valid():  # DE1
    decision, reason = decide(ORDER, VERIFIED, [line(), line("COL1200-XL-BEI", quantity=4)])
    assert decision == "ready"
    assert "CLT24592" in reason


@pytest.mark.parametrize("status", ["ambiguous", "not_found", "inactive", "conflict"])
def test_follow_up_for_unresolved_line(status):  # DE2
    assert decide(ORDER, VERIFIED, [line(), line("SCK1350-L-GRY", status=status)])[0] == "follow_up"


@pytest.mark.parametrize("quantity_status", ["missing", "invalid", "conflicting"])
def test_follow_up_for_bad_quantity(quantity_status):  # DE3
    assert decide(ORDER, VERIFIED, [line(quantity=None, quantity_status=quantity_status)])[0] == "follow_up"


def test_follow_up_without_lines():  # DE4
    assert decide(ORDER, VERIFIED, [])[0] == "follow_up"


def test_follow_up_for_duplicate_product():  # DE5, decision D8
    decision, reason = decide(ORDER, VERIFIED, [line(quantity=2), line(quantity=3)])
    assert decision == "follow_up"
    assert "SCK1024-M-BLK is requested more than once" in reason


def test_follow_up_for_mixed_request():  # DE6, decision D9
    mixed = Classification("order_request", ("appointment_request",))
    assert decide(mixed, VERIFIED, [line()])[0] == "follow_up"


@pytest.mark.parametrize("status", ["inactive", "no_account_id", "not_found", "ambiguous", "conflict"])
def test_blocked_for_unverified_customer(status):  # DE7
    customer = BEATRICE if status in ("inactive", "no_account_id") else None
    match = CustomerMatch(status, customer, None, (), ())
    assert decide(ORDER, match, None)[0] == "blocked"


@pytest.mark.parametrize("category", ["appointment_request", "product_information_request", "other"])
def test_not_order_for_non_orders(category):  # DE8
    assert decide(Classification(category), None, None)[0] == "not_order"
