"""End to end: supplied .msg files and documented synthetic emails through the real
classification, ERP lookups, extraction, matching and decision logic."""

import json
import shutil
from pathlib import Path

import pytest

from helpers import (
    BEATRICE, EMAILS_DIR, EMAIL_01, EMAIL_03, EMAIL_05, EMAIL_06, EMAIL_14, EMAIL_21, EMAIL_28,
    EMAIL_41, EMAIL_42, EMAIL_46, email_path, ground_truth_row, make_email,
)
from order_triage import pipeline
from order_triage.__main__ import main
from order_triage.models import CATEGORIES, CUSTOMER_STATUSES, DECISIONS, MATCH_STATUSES, QUANTITY_STATUSES
from order_triage.pipeline import process_email, process_file

# Expected values for email 01, checked by hand against customers.csv line 28
# (REC000026,CLT24592,...,true), products.csv line 478 (COL1200-XL-BEI,...,true) and
# line 15 (SCK1024-S-RED,...,true), and against its ground-truth row (test below).
EMAIL_01_ACCOUNT = "CLT24592"
EMAIL_01_LINES = [("COL1200-XL-BEI", 4), ("SCK1024-S-RED", 8)]


def lines_of(result):
    return [(l["product_code"], l["quantity"], l["match_status"]) for l in result["lines"]]


def test_email_01_ready(erp):  # T1: success, two quantities kept apart
    result = process_file(email_path(EMAIL_01), erp)
    assert result["decision"] == "ready"
    customer = result["customer"]
    assert (customer["account_id"], customer["record_id"], customer["verified"], customer["matched_by"]) == (
        "CLT24592", "REC000026", True, "account_id")
    assert lines_of(result) == [("COL1200-XL-BEI", 4, "matched"), ("SCK1024-S-RED", 8, "matched")]
    assert [l["matched_by"] for l in result["lines"]] == ["code", "description"]


def test_email_01_literals_match_ground_truth():  # T2: the only test that reads the ground truth
    row = ground_truth_row(EMAIL_01)
    assert row["customer_identification"]["customer_account_id"] == EMAIL_01_ACCOUNT
    assert row["customer_identification"]["verification"] == "verified"
    articles = row["articles"]
    assert [(a["product_code"], a["quantity"]) for a in articles] == EMAIL_01_LINES
    assert all(a["exists"] and a["resolution"] == "resolved" for a in articles)


def test_email_03_missing_quantity_follow_up(erp):  # T3
    result = process_file(email_path(EMAIL_03), erp)
    assert result["decision"] == "follow_up"
    assert (result["customer"]["account_id"], result["customer"]["record_id"]) == ("CLT62581", "REC000092")
    assert lines_of(result) == [("COL1200-XL-BEI", None, "matched"), ("SCK9087-L-RED", 3, "matched")]
    assert [l["quantity_status"] for l in result["lines"]] == ["missing", "stated"]


def test_email_06_inactive_customer_blocked(erp):  # T4
    result = process_file(email_path(EMAIL_06), erp)
    assert result["decision"] == "blocked"
    assert result["customer"]["status"] == "inactive"
    assert result["customer"]["record_id"] == "REC000028"
    assert result["customer"]["verified"] is False
    assert result["lines"] is None


def test_email_14_customer_without_account_id_blocked(erp):  # T5
    result = process_file(email_path(EMAIL_14), erp)
    assert result["decision"] == "blocked"
    assert (result["customer"]["status"], result["customer"]["record_id"], result["customer"]["account_id"]) == (
        "no_account_id", "REC000075", None)
    assert result["lines"] is None


def test_email_05_appointment_not_order(erp):  # T6
    result = process_file(email_path(EMAIL_05), erp)
    assert (result["decision"], result["category"]) == ("not_order", "appointment_request")
    assert result["customer"] is None and result["lines"] is None  # no lookup happened


def test_email_42_information_request_not_order(erp):  # T7
    result = process_file(email_path(EMAIL_42), erp)
    assert (result["decision"], result["category"]) == ("not_order", "product_information_request")
    assert result["customer"] is None and result["lines"] is None


def test_readme_example_two_units_ready(erp):  # T8
    email = make_email("Hello, I would like to order 2 pairs of SCK1024-M-BLK. My customer number is CLT24592.")
    result = process_email(email, erp)
    assert result["decision"] == "ready"
    assert result["customer"]["account_id"] == "CLT24592"
    assert lines_of(result) == [("SCK1024-M-BLK", 2, "matched")]


def test_readme_example_without_size_follow_up(erp):  # T9
    email = make_email(
        "Hello, I would like to order 2 pairs of Herrenstrümpfe Business Classic in black. "
        "My customer number is CLT24592."
    )
    result = process_email(email, erp)
    assert result["decision"] == "follow_up"
    (line,) = result["lines"]
    assert (line["match_status"], line["product_code"], line["quantity"]) == ("ambiguous", None, 2)
    assert line["candidates"] == [
        "SCK1024-XS-BLK", "SCK1024-S-BLK", "SCK1024-M-BLK", "SCK1024-L-BLK", "SCK1024-XL-BLK"]


def test_unknown_and_known_products_keep_their_quantities(erp):  # T10
    email = make_email("Please send 3 pairs of COL9983-S-BLK and 2 pairs of SCK1024-M-BLK. Customer number CLT24592.")
    result = process_email(email, erp)
    assert result["decision"] == "follow_up"
    assert lines_of(result) == [(None, 3, "not_found"), ("SCK1024-M-BLK", 2, "matched")]
    assert result["lines"][0]["requested_code"] == "COL9983-S-BLK"


def test_inactive_product_not_ready(erp):  # T11
    email = make_email("I would like to order 2 pairs of SCK1024-XS-BEI. Customer number CLT24592.")
    result = process_email(email, erp)
    assert result["decision"] == "follow_up"
    assert lines_of(result) == [("SCK1024-XS-BEI", 2, "inactive")]


def test_filename_is_ignored(erp, tmp_path):  # T12: a misleading filename (deliberately fake)
    copy = tmp_path / "CLT99999 - Ordine.msg"
    shutil.copyfile(email_path(EMAIL_01), copy)
    original = process_file(email_path(EMAIL_01), erp)
    renamed = process_file(copy, erp)
    assert renamed["source"] == "CLT99999 - Ordine.msg"
    assert {k: v for k, v in renamed.items() if k != "source"} == {k: v for k, v in original.items() if k != "source"}
    assert renamed["customer"]["account_id"] == "CLT24592"


def test_corrupt_msg_is_error(erp, tmp_path):  # T13
    broken = tmp_path / "broken.msg"  # deliberately fake
    broken.write_bytes(b"not an outlook message")
    result = process_file(broken, erp)
    assert result["decision"] == "error"
    assert result["error"]["stage"] == "parse"
    assert result["error"]["type"] == "MsgParseError"
    assert result["customer"] is None and result["lines"] is None


def test_stage_exception_is_error_not_ready(erp, monkeypatch):  # T14
    def boom(item, erp):
        raise RuntimeError("boom")

    monkeypatch.setattr(pipeline, "match_item", boom)
    result = process_file(email_path(EMAIL_01), erp)
    assert result["decision"] == "error"
    assert result["error"] == {"stage": "match", "type": "RuntimeError", "message": "boom"}
    assert result["lines"] is None
    assert result["customer"]["account_id"] == "CLT24592"  # the lookup did run before the failure


def test_mixed_request_never_ready(erp):  # T15, decision D9
    email = make_email(
        "I would like to order 2 pairs of SCK1024-M-BLK. Could we also schedule a meeting next week? "
        "Customer number CLT24592."
    )
    result = process_email(email, erp)
    assert result["decision"] == "follow_up"
    assert result["other_requests"] == ["appointment_request"]
    assert lines_of(result) == [("SCK1024-M-BLK", 2, "matched")]


@pytest.mark.parametrize(
    "name, decision, account_id, record_id, lines",
    [
        (EMAIL_28, "ready", "CLT94259", "REC000138", [("SCK1350-L-GRY", 1, "matched")]),
        (EMAIL_41, "follow_up", "CLT88104", "REC000126",
         [("SCK1350-XL-BLK", 10, "matched"), ("SCK1142-S-BEI", 5, "matched"), (None, 12, "not_found")]),
        (EMAIL_46, "follow_up", "CLT52504", "REC000074",
         [("CHS6100-S-GRN", 10, "matched"), (None, None, "not_found")]),
        (EMAIL_21, "blocked", None, "REC000111", None),
    ],
)
def test_other_closely_read_emails(erp, name, decision, account_id, record_id, lines):
    # Expected values from reading each email and the ERP rows (PLAN.md §2.3).
    result = process_file(email_path(name), erp)
    assert result["decision"] == decision
    assert (result["customer"]["account_id"], result["customer"]["record_id"]) == (account_id, record_id)
    assert (lines_of(result) if result["lines"] is not None else None) == lines


def test_contract_invariants_on_all_supplied_emails(erp):  # T16: asserts rules, not answers
    files = sorted(EMAILS_DIR.glob("*.msg"))
    assert len(files) == 50
    for path in files:
        result = process_file(path, erp)
        where = path.name
        assert result["decision"] in DECISIONS and result["decision"] != "error", where
        assert result["category"] in CATEGORIES, where
        customer, lines = result["customer"], result["lines"]
        if result["decision"] == "not_order":
            assert customer is None and lines is None, where
        else:
            assert customer["status"] in CUSTOMER_STATUSES, where
            assert customer["verified"] == (customer["status"] == "verified"), where
        if result["decision"] == "blocked":
            assert customer["verified"] is False and lines is None, where
        for line in lines or []:
            assert line["match_status"] in MATCH_STATUSES, where
            assert line["quantity_status"] in QUANTITY_STATUSES, where
            assert (line["quantity"] is not None) == (line["quantity_status"] == "stated"), where
            assert (line["product_code"] is not None) == (line["match_status"] in ("matched", "inactive")), where
        if result["decision"] == "ready":
            assert customer["verified"] and lines, where
            assert all(l["match_status"] == "matched" and l["quantity_status"] == "stated" for l in lines), where
            codes = [l["product_code"] for l in lines]
            assert len(codes) == len(set(codes)) and result["other_requests"] == [], where


def test_cli_prints_json(capsys):  # T17
    exit_code = main([str(email_path(EMAIL_01))])
    assert exit_code == 0
    result = json.loads(capsys.readouterr().out)
    assert (result["decision"], result["customer"]["account_id"]) == ("ready", "CLT24592")


def test_cli_reports_unloadable_erp(capsys, tmp_path):
    exit_code = main([str(email_path(EMAIL_01)), "--data-dir", str(tmp_path)])
    assert exit_code == 2
    result = json.loads(capsys.readouterr().out)
    assert (result["decision"], result["error"]["stage"]) == ("error", "erp_load")


def test_package_never_reads_ground_truth():  # G1
    package = Path(pipeline.__file__).parent
    for source in package.glob("*.py"):
        assert "email_ground_truth" not in source.read_text(encoding="utf-8"), source.name
