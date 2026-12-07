"""Extraction: each requested product keeps its own size, colour and quantity (README R4,
PLAN.md §6.4-6.5). Bodies of supplied emails are read from the .msg files; vocabulary
(product names, code prefixes) comes from the real catalogue."""

import pytest

from helpers import EMAIL_01, EMAIL_03, EMAIL_06, EMAIL_14, EMAIL_41, EMAIL_46, email_path
from order_triage.extract import extract_items, order_text
from order_triage.msg_reader import read_msg


def items_of(body, erp):
    return extract_items(body, erp.product_names, erp.family_prefixes)


def items_of_email(name, erp):
    return items_of(read_msg(email_path(name)).body, erp)


def test_codes_with_quantity_before(erp):  # X1, email 14: "9 paia di COL9983-S-BLK, 2 paia di ... e 4 paia di ..."
    items = items_of_email(EMAIL_14, erp)
    assert [(i.code, i.quantity) for i in items] == [
        ("COL9983-S-BLK", 9),
        ("SCK3308-XS-BEI", 2),
        ("SCK3102-XS-GRY", 4),
    ]


def test_quantity_before_and_after(erp):  # X2, email 01
    items = items_of_email(EMAIL_01, erp)
    assert len(items) == 2  # nothing from the address "49, 6788" or from "CLT24592"
    first, second = items
    assert (first.code, first.name, first.quantity, first.quantity_status) == (
        "COL1200-XL-BEI", "Kniestrümpfe Elegance", 4, "stated")
    assert (second.code, second.name, second.size, second.colour, second.quantity) == (
        None, "Herrenstrümpfe Business Classic", "S", "Red", 8)


def test_missing_quantity_not_borrowed(erp):  # X3, email 03
    first, second = items_of_email(EMAIL_03, erp)
    assert (first.code, first.quantity, first.quantity_status) == ("COL1200-XL-BEI", None, "missing")
    assert (second.name, second.size, second.colour, second.quantity) == (
        "Bambussocken Allergikerfreundlich", "L", "Red", 3)


def test_unit_words_and_dozen(erp):  # X4, email 41: "10 Stück", "5 Stück", "ein Dutzend"
    items = items_of_email(EMAIL_41, erp)
    assert [i.code for i in items] == ["SCK1350-XL-BLK", "SCK1142-S-BEI", "SCK9650-XL-BLU"]
    assert [i.quantity for i in items] == [10, 5, 12]  # the "3er" in the third name is not a quantity


def test_signature_and_unknown_description(erp):  # X5, email 46 (signature has "1 Patel Junction")
    first, second = items_of_email(EMAIL_46, erp)
    assert (first.code, first.quantity) == ("CHS6100-S-GRN", 10)
    assert (second.code, second.name, second.generic) == (None, None, True)
    assert (second.size, second.colour, second.quantity, second.quantity_status) == ("M", "Beige", None, "missing")
    assert second.text == "des Bamboo Ankle Warmers, chaussette taille M, beige"


def test_words_inside_name_are_not_attributes(erp):  # X6
    (item,) = items_of("3 paires de Kompressionsstrümpfe Schwarz M, taille L, rouge", erp)
    assert (item.name, item.size, item.colour, item.quantity) == ("Kompressionsstrümpfe Schwarz M", "L", "Red", 3)


def test_digits_inside_name_are_not_quantities(erp):  # X7
    (item,) = items_of("Damen Feinstrümpfe 20 DEN, taille M, noir", erp)
    assert (item.name, item.size, item.colour) == ("Damen Feinstrümpfe 20 DEN", "M", "Black")
    assert (item.quantity, item.quantity_status) == (None, "missing")


def test_zero_negative_and_conflicting_quantities(erp):  # X8
    (zero,) = items_of("0 paires de SCK1024-M-BLK", erp)
    assert (zero.quantity, zero.quantity_status, zero.quantity_values) == (None, "invalid", (0,))
    (negative,) = items_of("-2 paires de SCK1024-M-BLK", erp)
    assert (negative.quantity, negative.quantity_status) == (None, "invalid")
    (two,) = items_of("2 paires de SCK1024-M-BLK, en 3 exemplaires", erp)
    assert (two.quantity, two.quantity_status, two.quantity_values) == (None, "conflicting", (2, 3))


def test_order_without_products(erp):  # X9, email 06: only a delivery address
    assert items_of_email(EMAIL_06, erp) == []


def test_unrecognised_item_is_kept(erp):  # X10: never silently dropped
    (item,) = items_of("2 pairs of Merino hiking socks, size M, black", erp)
    assert (item.code, item.name, item.generic) == (None, None, True)
    assert (item.size, item.colour, item.quantity) == ("M", "Black", 2)


def test_attributes_without_any_product_word_become_an_item(erp):
    (item,) = items_of("Bonjour, je voudrais des Bamboo Ankle Warmers taille M, beige. Merci.", erp)
    assert (item.code, item.name, item.generic, item.size, item.colour) == (None, None, False, "M", "Beige")


@pytest.mark.parametrize(
    "body, expected",
    [
        ("zwei Paar SCK1024-M-BLK", 2),
        ("une paire de SCK1024-M-BLK", 1),
        ("a pair of SCK1024-M-BLK", 1),
        ("SCK1024-M-BLK x 3", 3),
        ("4x SCK1024-M-BLK", 4),
        ("SCK1024-M-BLK, quantité: 6", 6),
        ("2 dozen SCK1024-M-BLK", 24),
        ("7 blaue SCK1024-M-BLK", 7),  # bare number before the product
    ],
)
def test_quantity_forms(body, expected, erp):
    (item,) = items_of(body, erp)
    assert (item.quantity, item.quantity_status) == (expected, "stated")


@pytest.mark.parametrize(
    "body",
    [
        "ein paar SCK1024-M-BLK",  # German "a few", not "one pair"
        "SCK1024-M-BLK 3",  # a bare number after the product is not read
        "Bestellung vom 12/10: SCK1024-M-BLK",  # a date is not a quantity
        "SCK1024-M-BLK at a unit price of 8.90",
        "SCK1024-M-BLK, voir une pièce jointe",  # "une pièce jointe" is an attachment
    ],
)
def test_numbers_that_are_not_quantities(body, erp):
    (item,) = items_of(body, erp)
    assert (item.quantity, item.quantity_status) == (None, "missing")


def test_partial_codes_and_two_sizes(erp):
    family_only, with_size = items_of("SCK1024, 2 paires; SCK1024-M, 3 paires", erp)
    assert (family_only.code, with_size.code) == ("SCK1024", "SCK1024-M")
    (item,) = items_of("Laufsocken Marathon Pro, size M/L, black, 2 pairs", erp)
    assert (item.size, item.size_conflict) == (None, True)


def test_order_text_blanks_signature_greeting_and_delivery():
    body = "Hello, please send 2 pairs. Deliver to Main Street 12, 3000 Bern.\n\nBest regards,\nAnna\n1 Test Road"
    cleaned = order_text(body)
    assert len(cleaned) == len(body)
    assert "Hello" not in cleaned and "Main Street" not in cleaned and "Test Road" not in cleaned
    assert "please send 2 pairs." in cleaned
