"""Load the ERP CSV files into memory and answer lookups.

Every CSV value stays a string (IDs and phones keep their leading zeros); the
only conversion is `is_active`, which must be exactly "true" or "false".
Lookups return *all* matching records, active or not, so callers can tell a
unique match from an ambiguous one.
"""

import csv
import re
import unicodedata
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from .models import Customer, Product
from .text import digits, fold


class ErpDataError(Exception):
    """The ERP files are missing or malformed (a technical failure, not a business outcome)."""


CUSTOMER_COLUMNS = ("record_id", "customer_account_id", "email", "phone", "is_active")
PRODUCT_COLUMNS = ("product_code", "product_name", "size", "color", "is_active")
PRODUCT_CODE = re.compile(r"^([A-Z]{3}\d{4})-([A-Z]{1,2})-([A-Z]{3})$")


def parse_bool(value: str, where: str) -> bool:
    """'true' -> True, 'false' -> False (any case, surrounding spaces ignored); anything else fails.

    Never use bool(value): bool("false") is True.
    """
    text = value.strip().lower()
    if text == "true":
        return True
    if text == "false":
        return False
    raise ErpDataError(f"{where}: is_active must be 'true' or 'false', got {value!r}")


def phone_key(raw: str) -> str | None:
    """Comparable form of a phone number: the last 8 digits, after dropping a "(0)" trunk marker.

    "+43 732 36783 777" and "0732 36783777" both give "36783777". Eight (not nine)
    because REC000036's number "07/ 026 21 74" has only nine digits including its
    trunk 0, so its international form "+32 7 026 21 74" only agrees on eight.
    Returns None when fewer than 8 digits remain.
    """
    number = digits(raw.replace("(0)", ""))
    return number[-8:] if len(number) >= 8 else None


@dataclass
class Erp:
    customers: list[Customer]
    products: dict[str, Product]  # exact code -> variant
    families: dict[str, list[Product]]  # family code -> all its variants, in catalogue order
    _by_account: dict[str, list[Customer]] = field(default_factory=dict, repr=False)
    _by_phone: dict[str, list[Customer]] = field(default_factory=dict, repr=False)
    _by_email: dict[str, list[Customer]] = field(default_factory=dict, repr=False)
    _families_by_name: dict[str, list[str]] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        for customer in self.customers:
            if customer.account_id:
                self._by_account.setdefault(customer.account_id.upper(), []).append(customer)
            key = phone_key(customer.phone)
            if key:
                self._by_phone.setdefault(key, []).append(customer)
            if customer.email:
                self._by_email.setdefault(customer.email.lower(), []).append(customer)
        for family, variants in self.families.items():
            name_key = fold(variants[0].name)
            if family not in self._families_by_name.setdefault(name_key, []):
                self._families_by_name[name_key].append(family)

    # ---- customer lookups (every matching record, active or not) ----
    def by_account_id(self, account_id: str) -> list[Customer]:
        return list(self._by_account.get(account_id.strip().upper(), []))

    def by_phone(self, raw: str) -> list[Customer]:
        key = phone_key(raw)
        return list(self._by_phone.get(key, [])) if key else []

    def by_email(self, address: str) -> list[Customer]:
        return list(self._by_email.get(address.strip().lower(), []))

    # ---- catalogue lookups ----
    def variants(self, family: str, size: str | None = None, colour: str | None = None) -> list[Product]:
        """All variants of `family` (active and inactive) that fit the stated size and colour."""
        return [
            p
            for p in self.families.get(family, [])
            if (size is None or p.size == size) and (colour is None or p.colour == colour)
        ]

    def families_for_name(self, name: str) -> tuple[str, ...]:
        """Family codes whose product name equals `name` (ignoring case and accents)."""
        return tuple(self._families_by_name.get(fold(name), []))

    @cached_property
    def product_names(self) -> tuple[str, ...]:
        return tuple(variants[0].name for variants in self.families.values())

    @cached_property
    def family_prefixes(self) -> tuple[str, ...]:
        return tuple(sorted({family[:3] for family in self.families}))

    @cached_property
    def colour_codes(self) -> dict[str, str]:
        """Code suffix -> colour name, e.g. "BLK" -> "Black" (derived from the catalogue)."""
        return {p.code.rsplit("-", 1)[1]: p.colour for p in self.products.values()}

    @cached_property
    def sizes(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(p.size for p in self.products.values()))


def load_erp(data_dir: Path) -> Erp:
    """Read erp/customers.csv and erp/products.csv under `data_dir`. Raises ErpDataError."""
    data_dir = Path(data_dir)
    customers = [
        Customer(
            record_id=_required(row, "record_id", where),
            account_id=row["customer_account_id"].strip() or None,
            email=row["email"].strip(),
            phone=row["phone"],
            is_active=parse_bool(row["is_active"], where),
        )
        for row, where in _rows(data_dir / "erp" / "customers.csv", CUSTOMER_COLUMNS)
    ]

    products: dict[str, Product] = {}
    families: dict[str, list[Product]] = {}
    for row, where in _rows(data_dir / "erp" / "products.csv", PRODUCT_COLUMNS):
        code = _required(row, "product_code", where).upper()
        parts = PRODUCT_CODE.match(code)
        if not parts:
            raise ErpDataError(f"{where}: product_code {code!r} is not FAMILY-SIZE-COLOUR")
        if code in products:
            raise ErpDataError(f"{where}: duplicate product_code {code!r}")
        product = Product(
            code=code,
            family=parts.group(1),
            name=unicodedata.normalize("NFC", _required(row, "product_name", where)),
            size=_required(row, "size", where).upper(),
            colour=_required(row, "color", where),
            is_active=parse_bool(row["is_active"], where),
        )
        products[code] = product
        families.setdefault(product.family, []).append(product)

    return Erp(customers=customers, products=products, families=families)


def _rows(path: Path, required: tuple[str, ...]):
    """Yield (row, "file:line") for each CSV record; multi-line quoted fields are handled by csv."""
    try:
        handle = open(path, newline="", encoding="utf-8")
    except OSError as exc:
        raise ErpDataError(f"cannot read {path}: {exc}") from exc
    with handle:
        reader = csv.DictReader(handle)
        missing = [column for column in required if column not in (reader.fieldnames or [])]
        if missing:
            raise ErpDataError(f"{path.name}: missing column(s) {', '.join(missing)}")
        for row in reader:
            yield row, f"{path.name}:{reader.line_num}"


def _required(row: dict, column: str, where: str) -> str:
    value = (row.get(column) or "").strip()
    if not value:
        raise ErpDataError(f"{where}: {column} is blank")
    return value
