"""Shared test helpers and the small synthetic ERP fixture.

Every value in SYNTHETIC_* is deliberately fake (SYN…, CLT0000x, TST…, @example.com)
and absent from the supplied data. It exists because the real ERP has no
duplicate identifiers and no family with fewer than 40 variants, so decisions
D2 and D5 (PLAN.md §3) could not be tested otherwise.
"""

import csv
import json
from pathlib import Path

from order_triage.models import Email

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "internship"
EMAILS_DIR = DATA_DIR / "emails"

EMAIL_01 = "01_Commande - CLT24592.msg"
EMAIL_03 = "03_Bestellung - CLT62581.msg"
EMAIL_05 = "05_Richiesta appuntamento.msg"
EMAIL_06 = "06_Order request - CLT26361.msg"
EMAIL_14 = "14_Ordine.msg"
EMAIL_21 = "21_Bestellung.msg"
EMAIL_28 = "28_Order.msg"
EMAIL_41 = "41_Bestellung_ Socken und Strümpfe.msg"
EMAIL_42 = "42_Richiesta informazioni prodotto SCK5012-S-BLU.msg"
EMAIL_46 = "46_Commande de chaussettes.msg"

# Sender of email 01; REC000026 / CLT24592 in customers.csv.
BEATRICE = "beatrice.pesendorfer@hotmail.de"


def email_path(name: str) -> Path:
    return EMAILS_DIR / name


def make_email(body: str, subject: str = "Order", sender: str | None = BEATRICE) -> Email:
    return Email(subject=subject, body=body, sender=sender)


def ground_truth_row(file_name: str) -> dict:
    """Tests only: the ground-truth row for one email, with its JSON cells decoded.

    The prototype never reads this file (see test_package_never_reads_ground_truth).
    """
    with open(DATA_DIR / "email_ground_truth.csv", newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["file"] == file_name:
                for column in ("classification", "customer_identification", "articles"):
                    row[column] = json.loads(row[column]) if row[column].strip() else None
                return row
    raise KeyError(file_name)


CUSTOMER_HEADER = (
    "record_id,customer_account_id,first_name,last_name,email,phone,street,postal_code,city,country,"
    "created_date,is_active"
)
PRODUCT_HEADER = (
    "product_code,product_name,category,article_type,size,color,unit_price,stock_quantity,reorder_level,"
    "supplier,is_active"
)

# Two synthetic customers sharing one phone number (+41 44 000 00 01 == 044 000 00 01,
# key "40000001"); only the first is active.
SYNTHETIC_CUSTOMERS = "\n".join([
    CUSTOMER_HEADER,
    "SYN000001,CLT00001,Test,One,first.synthetic@example.com,+41 44 000 00 01,Teststrasse 1,8000,Zurich,CH,2026-01-01,true",
    "SYN000002,CLT00002,Test,Two,second.synthetic@example.com,044 000 00 01,Teststrasse 2,8000,Zurich,CH,2026-01-01,false",
]) + "\n"

# TST0001 has two black variants (M active, L inactive); TST0002 has a single variant.
SYNTHETIC_PRODUCTS = "\n".join([
    PRODUCT_HEADER,
    "TST0001-M-BLK,Synthetic Socks One,Test,Socks,M,Black,1.0,1,1,SUP000,true",
    "TST0001-L-BLK,Synthetic Socks One,Test,Socks,L,Black,1.0,1,1,SUP000,false",
    "TST0002-S-RED,Synthetic Socks Two,Test,Socks,S,Red,1.0,1,1,SUP000,true",
]) + "\n"


def write_erp(folder: Path, customers: str = SYNTHETIC_CUSTOMERS, products: str = SYNTHETIC_PRODUCTS) -> Path:
    """Write a synthetic ERP under `folder`/erp and return `folder` (usable as data_dir)."""
    (folder / "erp").mkdir(parents=True, exist_ok=True)
    (folder / "erp" / "customers.csv").write_text(customers, encoding="utf-8")
    (folder / "erp" / "products.csv").write_text(products, encoding="utf-8")
    return folder
