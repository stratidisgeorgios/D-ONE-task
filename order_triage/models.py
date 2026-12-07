"""Plain data passed between the stages. No logic beyond tiny convenience properties."""

from dataclasses import dataclass

# Allowed values, kept in one place so the output contract is easy to check.
CATEGORIES = ("order_request", "appointment_request", "product_information_request", "other")
CUSTOMER_STATUSES = ("verified", "inactive", "no_account_id", "not_found", "ambiguous", "conflict")
MATCH_STATUSES = ("matched", "ambiguous", "not_found", "inactive", "conflict")
QUANTITY_STATUSES = ("stated", "missing", "invalid", "conflicting")
DECISIONS = ("ready", "follow_up", "blocked", "not_order", "error")


@dataclass(frozen=True)
class Email:
    """What the prototype is allowed to read. There is deliberately no filename here."""

    subject: str
    body: str
    sender: str | None


@dataclass(frozen=True)
class Customer:
    record_id: str
    account_id: str | None  # None when the CSV cell is blank
    email: str
    phone: str  # kept exactly as written in the CSV
    is_active: bool


@dataclass(frozen=True)
class Product:
    code: str  # exact variant, e.g. "SCK1024-M-BLK"
    family: str  # e.g. "SCK1024"
    name: str
    size: str  # XS, S, M, L, XL
    colour: str  # Black, White, Grey, Navy, Beige, Red, Blue, Green
    is_active: bool


@dataclass(frozen=True)
class Classification:
    category: str  # one of CATEGORIES
    other_requests: tuple[str, ...] = ()  # non-order requests found inside an order email

    @property
    def is_order(self) -> bool:
        return self.category == "order_request"


@dataclass(frozen=True)
class LookupStep:
    by: str  # "account_id" | "phone" | "email"
    record_ids: tuple[str, ...]  # every record this identifier matched (active or not)


@dataclass(frozen=True)
class CustomerMatch:
    status: str  # one of CUSTOMER_STATUSES
    customer: Customer | None  # the record the cascade chose, if any
    matched_by: str | None
    quoted_ids: tuple[str, ...]  # account IDs written in the email
    lookup: tuple[LookupStep, ...]

    @property
    def verified(self) -> bool:
        return self.status == "verified"


@dataclass(frozen=True)
class RequestedItem:
    """One product request as written in the email, before any catalogue lookup."""

    text: str  # the email text this item came from
    code: str | None = None  # code as written, upper-cased: "SCK1024-M-BLK", "SCK1024", "SCK1024-M"
    name: str | None = None  # catalogue product name found in the text
    generic: bool = False  # only a generic word such as "socks" or "chaussette" was found
    size: str | None = None
    size_raw: str | None = None  # a stated size that is not a catalogue size, e.g. "39"
    size_conflict: bool = False  # two different sizes stated
    colour: str | None = None
    colour_conflict: bool = False  # two different colours stated
    quantity: int | None = None  # set only when quantity_status == "stated"
    quantity_status: str = "missing"  # one of QUANTITY_STATUSES
    quantity_values: tuple[int, ...] = ()  # every distinct value found (for notes)


@dataclass(frozen=True)
class Line:
    """A requested item after catalogue matching."""

    item: RequestedItem
    match_status: str  # one of MATCH_STATUSES
    product_code: str | None = None  # set only for "matched" and "inactive"
    matched_by: str | None = None  # "code" | "description"
    candidates: tuple[str, ...] = ()  # every fitting variant when "ambiguous"
    note: str | None = None
