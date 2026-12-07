"""Matching: an accepted product is one exact, active variant; anything else is reported,
never guessed (README R3, PLAN.md §6.6, decisions D4-D6)."""

from order_triage.match import match_item
from order_triage.models import RequestedItem


def item(**fields):
    return RequestedItem(text="test item", **fields)


def test_exact_code_matched(erp):  # P1
    line = match_item(item(code="SCK1024-M-BLK"), erp)
    assert (line.match_status, line.product_code, line.matched_by) == ("matched", "SCK1024-M-BLK", "code")


def test_unknown_code_not_found(erp):  # P2 (COL9983-S-BLK appears in email 14; it is not in the catalogue)
    line = match_item(item(code="COL9983-S-BLK"), erp)
    assert (line.match_status, line.product_code) == ("not_found", None)


def test_inactive_variant_not_accepted(erp):  # P3
    line = match_item(item(code="SCK1024-XS-BEI"), erp)
    assert (line.match_status, line.product_code) == ("inactive", "SCK1024-XS-BEI")


def test_description_resolves_exact_variant(erp):  # P4: wrong variant of the right product
    line = match_item(item(name="Herrenstrümpfe Business Classic", size="S", colour="Red"), erp)
    assert line.product_code == "SCK1024-S-RED"  # equality, not just the SCK1024 family
    assert (line.match_status, line.matched_by) == ("matched", "description")


def test_missing_size_is_ambiguous(erp):  # P5 (README: same product without a size -> follow-up)
    line = match_item(item(name="Herrenstrümpfe Business Classic", colour="Black"), erp)
    assert line.match_status == "ambiguous"
    assert line.product_code is None
    assert line.candidates == (
        "SCK1024-XS-BLK", "SCK1024-S-BLK", "SCK1024-M-BLK", "SCK1024-L-BLK", "SCK1024-XL-BLK")


def test_missing_colour_counts_inactive_variants(erp):  # P6, decision D5
    line = match_item(item(name="Laufsocken Marathon Pro", size="L"), erp)
    assert line.match_status == "ambiguous"
    assert line.candidates == (
        "SCK1350-L-BLK", "SCK1350-L-WHT", "SCK1350-L-GRY", "SCK1350-L-NVY",
        "SCK1350-L-BEI", "SCK1350-L-RED", "SCK1350-L-BLU", "SCK1350-L-GRN")  # -RED is inactive


def test_code_contradicted_by_text(erp):  # P7, decision D4
    line = match_item(item(code="COL1200-XL-BEI", size="M"), erp)
    assert (line.match_status, line.product_code) == ("conflict", None)
    line = match_item(item(code="COL1200-XL-BEI", name="Laufsocken Marathon Pro"), erp)
    assert (line.match_status, line.product_code) == ("conflict", None)


def test_unknown_code_not_replaced_by_name(erp):  # P8, decision D6 (email 41)
    line = match_item(item(code="SCK9650-XL-BLU", name="Damen Sneaker-Socken Pastel 3er"), erp)
    assert (line.match_status, line.product_code) == ("not_found", None)  # never CHS6300-XL-BLU
    assert "CHS6300" in line.note  # the hint for a person


def test_family_code_only_is_ambiguous(erp):  # P9
    line = match_item(item(code="SCK1024"), erp)
    assert (line.match_status, len(line.candidates)) == ("ambiguous", 40)


def test_partial_code_with_stated_attributes_is_exact(erp):
    line = match_item(item(code="SCK1024-M", colour="Black"), erp)
    assert (line.match_status, line.product_code, line.matched_by) == ("matched", "SCK1024-M-BLK", "description")


def test_single_variant_and_inactive_in_ambiguity(synthetic_erp):  # P10, decision D5
    line = match_item(item(name="Synthetic Socks One", colour="Black"), synthetic_erp)
    assert (line.match_status, line.candidates) == ("ambiguous", ("TST0001-M-BLK", "TST0001-L-BLK"))
    line = match_item(item(name="Synthetic Socks Two"), synthetic_erp)
    assert (line.match_status, line.product_code) == ("matched", "TST0002-S-RED")


def test_misleading_name_resolves_stated_variant(erp):  # P11
    line = match_item(item(name="Kompressionsstrümpfe Schwarz M", size="L", colour="Red"), erp)
    assert line.product_code == "CHS2201-L-RED"  # not CHS2201-M-BLK


def test_generic_item_not_found(erp):  # P12
    line = match_item(item(generic=True, size="M", colour="Black"), erp)
    assert (line.match_status, line.product_code) == ("not_found", None)


def test_unsupported_size_not_found(erp):
    line = match_item(item(name="Laufsocken Marathon Pro", size_raw="XXL", colour="Black"), erp)
    assert (line.match_status, line.product_code) == ("not_found", None)
