"""ERP loading: every record read, explicit booleans, IDs and phones kept as strings."""

import pytest

from helpers import CUSTOMER_HEADER, SYNTHETIC_PRODUCTS, write_erp
from order_triage.erp import ErpDataError, load_erp, parse_bool, phone_key


def test_loads_every_record(erp):  # E1
    # customers.csv has 158 physical lines for 150 records: 7 GB streets contain a newline.
    assert len(erp.customers) == 150
    assert len(erp.products) == 1200
    assert len(erp.families) == 30
    assert erp.family_prefixes == ("CHS", "COL", "SCK")
    multi_line = next(c for c in erp.customers if c.record_id == "REC000037")
    assert multi_line.account_id is not None  # the row after the embedded newline was parsed intact


def test_active_flags_parsed_explicitly(erp):  # E2
    inactive = next(c for c in erp.customers if c.record_id == "REC000028")
    assert (inactive.account_id, inactive.is_active) == ("CLT26361", False)
    assert erp.products["SCK1024-XS-BEI"].is_active is False
    assert erp.products["SCK1024-M-BLK"].is_active is True
    assert sum(not c.is_active for c in erp.customers) == 1
    assert sum(not p.is_active for p in erp.products.values()) == 108


@pytest.mark.parametrize("value", ["yes", ""])
def test_invalid_boolean_rejected(tmp_path, value):  # E3
    customers = CUSTOMER_HEADER + "\nSYN000001,CLT00001,Test,One,a@example.com,044 000 00 01,x,1,x,CH,2026-01-01," + value + "\n"
    with pytest.raises(ErpDataError, match=r"customers\.csv:2: is_active"):
        load_erp(write_erp(tmp_path, customers=customers, products=SYNTHETIC_PRODUCTS))


def test_parse_bool_never_uses_truthiness():  # E3 (unit)
    assert parse_bool("false", "x") is False
    assert parse_bool(" TRUE ", "x") is True
    with pytest.raises(ErpDataError):
        parse_bool("0", "x")


def test_missing_file_is_a_data_error(tmp_path):  # E3 (unit)
    with pytest.raises(ErpDataError, match="cannot read"):
        load_erp(tmp_path)


def test_ids_and_phones_stay_strings(erp):  # E4
    by_record = {c.record_id: c for c in erp.customers}
    assert by_record["REC000075"].account_id is None
    assert by_record["REC000075"].phone == "0472269495"  # leading zero kept
    assert by_record["REC000026"].phone == "+43 732 36783 777"
    assert by_record["REC000026"].account_id == "CLT24592"


def test_phone_key_matches_formats():  # E5
    # A real CSV phone and the same number rewritten by hand in another format.
    assert phone_key("+43 732 36783 777") == phone_key("0732 36783777") == "36783777"  # REC000026
    # REC000036 has only 9 digits including its trunk 0: an 8-digit key is needed.
    assert phone_key("07/ 026 21 74") == phone_key("+32 7 026 21 74") == "70262174"
    assert phone_key("+41 (0)48 641 39 53") == phone_key("048 641 39 53")  # REC000003
    assert phone_key("12345") is None


def test_lookups_return_every_match(erp):
    assert [c.record_id for c in erp.by_account_id("clt24592")] == ["REC000026"]
    assert [c.record_id for c in erp.by_email(" Beatrice.Pesendorfer@Hotmail.de ")] == ["REC000026"]
    assert [c.record_id for c in erp.by_phone("Tel 0732 36783777")] == ["REC000026"]
    assert erp.by_account_id("CLT00000") == []  # deliberately fake ID
    assert erp.families_for_name("herrenstrumpfe business classic") == ("SCK1024",)
