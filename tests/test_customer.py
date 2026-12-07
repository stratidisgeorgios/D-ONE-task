"""Customer identification: account ID -> phone -> sender email; never verify a wrong,
inactive or ID-less customer (README R2, PLAN.md §6.2, decisions D1-D3, D13).

Fake values used on purpose (absent from customers.csv): CLT00000, unknown.sender@example.com,
nobody@example.com, and everything in the synthetic ERP.
"""

from helpers import BEATRICE, make_email
from order_triage.customer import find_account_ids, find_phone_numbers, identify_customer


def lookup(match):
    return [(step.by, list(step.record_ids)) for step in match.lookup]


def test_find_account_ids():  # K1
    assert find_account_ids("Mon numéro client est CLT24592.") == ["CLT24592"]
    assert find_account_ids("Kundennummer clt-24592") == ["CLT24592"]
    assert find_account_ids("SCK1024-M-BLK and CLT245921 and CLT2459") == []
    assert find_account_ids("CLT24592 ... CLT24592") == ["CLT24592"]


def test_find_phone_numbers_skips_addresses_and_dates():
    assert find_phone_numbers("Tel. 0732 36783777") == ["0732 36783777"]
    assert find_phone_numbers("Kallertstr. 697\n01701 Meiningen") == []  # never across lines
    assert find_phone_numbers("Lieferung am 2026-10-14") == []


def test_verified_by_account_id(erp):  # K2
    match = identify_customer(make_email("Mon numéro client est CLT24592.", sender=BEATRICE), erp)
    assert match.status == "verified"
    assert (match.customer.account_id, match.customer.record_id) == ("CLT24592", "REC000026")
    assert match.matched_by == "account_id"
    assert lookup(match) == [("account_id", ["REC000026"]), ("email", ["REC000026"])]


def test_unknown_customer_not_verified(erp):  # K3
    match = identify_customer(make_email("Customer CLT00000", sender="unknown.sender@example.com"), erp)
    assert match.status == "not_found"
    assert match.verified is False
    assert match.customer is None
    assert match.quoted_ids == ("CLT00000",)


def test_inactive_customer_not_verified(erp):  # K4
    match = identify_customer(make_email("Order for CLT26361", sender="bram.smith@hotmail.com"), erp)
    assert match.status == "inactive"
    assert match.verified is False
    assert (match.customer.record_id, match.customer.account_id) == ("REC000028", "CLT26361")


def test_record_without_account_id_not_verified(erp):  # K5
    match = identify_customer(make_email("Vorrei ordinare.", sender="henri.seguin@gmail.com"), erp)
    assert match.status == "no_account_id"
    assert match.verified is False
    assert match.customer.record_id == "REC000075"
    assert match.customer.account_id is None
    assert match.matched_by == "email"


def test_inactive_id_does_not_fall_through_to_active_sender(erp):  # K6, decision D1
    match = identify_customer(make_email("Order for CLT26361", sender=BEATRICE), erp)
    assert match.status == "inactive"
    assert match.customer.record_id == "REC000028"  # never REC000026 / CLT24592
    assert lookup(match) == [("account_id", ["REC000028"]), ("email", ["REC000026"])]


def test_conflicting_identifiers_block(erp):  # K7, decision D3
    # CLT24592 is REC000026; victor.fellner@vtxnet.ch is REC000138 (CLT94259). Both active.
    match = identify_customer(make_email("Order for CLT24592", sender="victor.fellner@vtxnet.ch"), erp)
    assert match.status == "conflict"
    assert match.verified is False
    assert lookup(match) == [("account_id", ["REC000026"]), ("email", ["REC000138"])]


def test_phone_used_when_no_account_id(erp):  # K8
    # REC000026's "+43 732 36783 777" rewritten by hand in national format.
    match = identify_customer(make_email("Bitte liefern. Tel. 0732 36783777", sender="unknown.sender@example.com"), erp)
    assert match.status == "verified"
    assert (match.customer.account_id, match.customer.record_id) == ("CLT24592", "REC000026")
    assert match.matched_by == "phone"
    assert lookup(match) == [("phone", ["REC000026"]), ("email", [])]


def test_unknown_sender_is_not_a_conflict(erp):  # K9
    match = identify_customer(make_email("Order for CLT24592", sender="unknown.sender@example.com"), erp)
    assert match.status == "verified"
    assert match.customer.account_id == "CLT24592"


def test_sender_email_case_insensitive(erp):  # K10
    match = identify_customer(make_email("Hello", sender="Beatrice.Pesendorfer@Hotmail.de"), erp)
    assert (match.status, match.customer.record_id, match.matched_by) == ("verified", "REC000026", "email")


def test_unknown_id_then_registered_sender(erp):  # decision D13
    match = identify_customer(make_email("Order for CLT00000", sender=BEATRICE), erp)
    assert (match.status, match.customer.account_id, match.matched_by) == ("verified", "CLT24592", "email")
    assert match.quoted_ids == ("CLT00000",)


def test_duplicate_identifier_is_not_unique(synthetic_erp):  # K11, decision D2
    # SYN000001 (active) and SYN000002 (inactive) share one phone number.
    body = "Tel. +41 44 000 00 01"
    match = identify_customer(make_email(body, sender="nobody@example.com"), synthetic_erp)
    assert match.status == "ambiguous"  # one active record among two is still not unique
    assert match.verified is False
    assert lookup(match) == [("phone", ["SYN000001", "SYN000002"]), ("email", [])]

    match = identify_customer(make_email(body, sender="first.synthetic@example.com"), synthetic_erp)
    assert (match.status, match.customer.account_id, match.matched_by) == ("verified", "CLT00001", "email")
