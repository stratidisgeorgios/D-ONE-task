"""Classification: a non-order must never be treated as an order (README R1, PLAN.md §6.3)."""

import pytest

from helpers import EMAIL_01, EMAIL_05, EMAIL_06, EMAIL_42, email_path
from order_triage.classify import classify
from order_triage.msg_reader import read_msg


def classify_email(name, erp):
    email = read_msg(email_path(name))
    return classify(email.subject, email.body, erp.product_names, erp.family_prefixes)


def classify_text(body, erp, subject=""):
    return classify(subject, body, erp.product_names, erp.family_prefixes)


@pytest.mark.parametrize("name", [EMAIL_01, EMAIL_06])
def test_order_keywords(name, erp):  # C1
    result = classify_email(name, erp)
    assert result.category == "order_request"
    assert result.other_requests == ()


def test_appointment_is_not_order(erp):  # C2
    result = classify_email(EMAIL_05, erp)
    assert result.category == "appointment_request"
    assert result.is_order is False


def test_info_request_with_valid_code_is_not_order(erp):  # C3 (email 42 quotes SCK5012-S-BLU)
    result = classify_email(EMAIL_42, erp)
    assert result.category == "product_information_request"
    assert result.is_order is False


def test_meeting_about_future_order_is_not_order(erp):  # C4
    result = classify_text("Could we schedule a meeting to discuss a future order?", erp)
    assert result.category == "appointment_request"


def test_mixed_order_and_appointment(erp):  # C5
    body = "I would like to order 2 pairs of SCK1024-M-BLK. Could we also schedule a meeting next week?"
    result = classify_text(body, erp)
    assert result.category == "order_request"
    assert result.other_requests == ("appointment_request",)


def test_product_list_is_order_and_smalltalk_is_other(erp):  # C6
    assert classify_text("2 pairs of SCK1024-M-BLK please.", erp).category == "order_request"
    assert classify_text("Thank you for the quick delivery.", erp).category == "other"


@pytest.mark.parametrize(
    "subject, expected",
    [
        ("Demande de rendez-vous", "appointment_request"),
        ("Terminanfrage", "appointment_request"),
        ("Richiesta informazioni su un prodotto", "product_information_request"),
        ("Bestellung", "order_request"),
        ("Ordine", "order_request"),
    ],
)
def test_subject_keywords_in_each_language(subject, expected, erp):
    assert classify_text("", erp, subject=subject).category == expected


def test_delivery_date_word_is_not_an_appointment(erp):
    # "Liefertermin" (delivery date) must not trigger the appointment word "Termin".
    result = classify_text("Ich möchte SCK1024-M-BLK bestellen, 2 Paar. Liefertermin bitte bestätigen.", erp)
    assert (result.category, result.other_requests) == ("order_request", ())
