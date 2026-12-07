# PLAN: email order triage prototype

> **Source of truth.** There is no `ASSIGNMENT.md` in this project or anywhere on the machine. The assignment text is [`data/internship/README.md`](data/internship/README.md), referred to below as **the README**. Quotes marked R1–R5 are its "Required behaviour" items 1–5.
>
> **How the facts in §2 were obtained.** Read-only throwaway scripts were run on 2026-12-07 from a scratch folder, using extract-msg 0.58.3 in a scratch virtualenv. Nothing under `data/` was changed.

---

## 1. Summary

1. A small Python package, `order_triage`, reads one `.msg` file with extract-msg, classifies it with multilingual keyword rules, and identifies the customer through the README's account ID → phone → sender email cascade over `customers.csv`.
2. For a verified customer, it extracts each product mention with its own quantity using deterministic rules, and matches each mention to one exact variant in `products.csv`.
3. A pure `decide()` function applies the README's five decisions, the pipeline returns one JSON object per email, and any technical failure becomes an explicit `error` result that names the stage.
4. Every rule prefers "unresolved" to a guess: no fuzzy matching, no defaults, no use of filenames, and no ground truth at runtime.
5. Tests are written first, with literal values checked against the CSV rows and the ground truth, and the build gets email 01 to `ready` end to end at about 2 h and fits in about 5 h, plus about 1 h of buffer for review.

---

## 2. Data findings (Step 1)

### 2.1 Observed: ERP CSVs

**`erp/customers.csv`**: 150 records and 12 columns (`record_id, customer_account_id, first_name, last_name, email, phone, street, postal_code, city, country, created_date, is_active`).

| Fact | Evidence |
|---|---|
| Encoding | UTF-8, LF line endings, no BOM |
| 158 physical lines for 150 records | 7 GB `street` values contain a newline, e.g. REC000037 `"Flat 0\nColes Hill"`. **Read with `csv`, never split lines.** |
| Blank cells | Only in `customer_account_id`, for 3 active records: REC000075 (henri.seguin@gmail.com), REC000087 (andree.navarro@sfr.fr) and REC000111 (milka.wagner@kabsi.at) |
| `is_active` | 149 `true` and 1 `false`: REC000028 / CLT26361 / bram.smith@hotmail.com. Only lowercase `true`/`false` occur. |
| Account IDs | 147 non-blank, all `CLT` + 5 digits, no duplicates |
| Duplicates | None by account ID, by email (case-insensitive), by phone (raw, digits only, or last 7/8/9 digits) or by full name |
| Countries | CH 25, BE 22, FR 22, DE 20, AT 19, NL 18, GB 14, IT 10 |
| Phone formats | See below |
| Emails | All lowercase, no whitespace. Most common domains: gmail.com 27, yahoo.com 20, hotmail.com 19 |

Phone formats: there are 49 distinct layouts.
- 71 numbers start with `+CC`, e.g. `+43 732 36783 777`.
- 31 contain a `(0)` trunk marker, e.g. `+41 (0)48 641 39 53`.
- The rest are national, with spaces, brackets, slashes or hyphens: `(010)-9477752`, `07/ 026 21 74`, `06272/21704303`.
- Five national numbers start with `00` or `(00`: REC000016 `0088356159` (DE), REC000115 `003-7613791` (NL), REC000119 `003 0756220` (NL) and REC000132 `(006)-2962015` (BE). **A leading `00` is therefore not an international prefix.**
- Digit counts range from 9 to 15. The shortest is REC000036 `07/ 026 21 74`, with 9 digits including the trunk 0.

**`erp/products.csv`**: 1,200 variants and 11 columns, no blank cells, no duplicate codes.

| Fact | Evidence |
|---|---|
| Code pattern (all 1,200) | `^(SCK\|CHS\|COL)\d{4}-(XS\|S\|M\|L\|XL)-(BLK\|WHT\|GRY\|NVY\|BEI\|RED\|BLU\|GRN)$`. 720 codes have a one-letter size and 480 a two-letter size. |
| Code agrees with columns | `size` always equals the size part of the code. The colour part maps 1:1: BLK Black, WHT White, GRY Grey, NVY Navy, BEI Beige, RED Red, BLU Blue, GRN Green. |
| Families | 30 families: SCK 18 (`Socks`), CHS 7 (`Chaussette`), COL 5 (`Collant`). **Every family has all 5 sizes × 8 colours = 40 variants**, one name and one price. |
| Sizes and colours | Each of XS/S/M/L/XL occurs 240 times; each of the 8 colours occurs 150 times. |
| Names | One name per family. No name is shared between families and none contains another. Most are German; three are French (`Chaussettes Femme Coton Doux`, `Chaussettes Homme Lin`, `Chaussettes Bébé Coton`) and one is Italian (`Calzini Uomo Classico`). |
| `is_active` | 1,092 `true` and 108 `false`, with 1–7 inactive per family and no family fully inactive. Every (family, colour) has ≥2 active sizes and every (family, size) has ≥4 active colours, so "only one active variant left" never occurs. |
| Shared words | `Kniestrümpfe` (COL1200 `Kniestrümpfe Elegance`, COL6200 `Herren Kniestrümpfe Ribbed`), `Kompressionsstrümpfe` (CHS2201, COL7100), `Sportsocken` (SCK3308, SCK3250), `Kindersocken` (SCK6654, SCK8200), plus `Damen`, `Sneaker`, `Chaussettes`, `Coton`, `Pro`, `3er`, `Pack` |

Words inside product names that look like sizes, colours or quantities:
- `Kompressionsstrümpfe Schwarz M` (CHS2201) contains a colour and a size, yet the family has all 40 variants (e.g. CHS2201-L-RED is active).
- `Kompressionsstrümpfe Reise L` (COL7100) contains a size.
- Six names contain digits: `Damen Feinstrümpfe 20 DEN`, `Sportsocken Coolmax 3er-Pack`, `Arbeitssocken Robust 3er-Pack`, `Kindersocken Bunt 5er-Pack`, `Kindersocken Tier-Motiv 7er-Pack` and `Damen Sneaker-Socken Pastel 3er`.

**`erp/orders.csv` (25 rows) and `erp/order_lines.csv` (62 rows)**: every customer and product code they reference exists, and quantities range from 1 to 20. They are background only, and the prototype does not read them.

### 2.2 Observed: all 50 emails (structural checks only, bodies not read)

- **Extraction:** extract-msg returns a non-empty subject, a non-empty body and a sender address from `__substg1.0_0C1F` for **all 50**.
  - There are no attachments.
  - Bodies are 102–343 characters with LF line breaks.
  - Every message also has an HTML body, which we don't need.
- **Sender:** `msg.sender` returns only the display name (e.g. `"Beatrice Pesendorfer"`), so the address must come from the 0C1F stream, as the README says.
- **Replies:** no email contains a reply or forward marker (`>`, `From:`, `Von:`, `-----Original`, `a écrit`, `schrieb`…).
- **Subject language** (from subject keywords): FR 14, DE 11, IT 16, EN 9.
- **Subject type:**
  - 42 subjects are order-like (Commande, Bestellung, Ordine, Order).
  - 6 are appointment-like (05, 11, 33, 38, 43, 47).
  - 2 are information requests (42, 48).
  - These counts equal the ground-truth category counts.
- **Customer IDs:**
  - 34 emails contain exactly one `CLT` + 5-digit ID in the subject and/or body, 16 contain none, and none contain two different IDs.
  - All 23 filenames that carry an ID also have it in the subject and body.
  - 49 of the 50 subjects equal the filename minus its `NN_` prefix; in 41, the `:` became `_`.
- **Phones:** **no email contains a phone number.** A pattern count found only two hits, both address numbers split across lines (21: `697 / 01701`, 41: `87/68 / 64205`). The phone step can only be exercised with synthetic test text.

### 2.3 Observed: close reading of 10 varied emails

Chosen by filename only, to cover four languages, with and without an ID, two non-orders, the inactive customer and descriptive orders.

| Email | Lang | Layout | Customer identifiers | Items as written | ERP facts |
|---|---|---|---|---|---|
| `01_Commande - CLT24592.msg` | FR | one line, no signature | subject + "Mon numéro client est CLT24592" | "**4 paires de** Kniestrümpfe Elegance (COL1200-XL-BEI)" · "Herrenstrümpfe Business Classic, taille S, rouges, **en 8 exemplaires**" | REC000026 active; COL1200-XL-BEI and SCK1024-S-RED both active. The delivery address "49, 6788" sits in the body. |
| `03_Bestellung - CLT62581.msg` | DE | paragraph + signature with address | subject + body | "Kniestrümpfe Elegance (COL1200-XL-BEI)" (**no quantity**) · "Bambussocken Allergikerfreundlich, Größe L, rot, **in 3 Exemplaren**" | REC000092 active; SCK9087-L-RED active. The sender domain is alice.it but the text is German. |
| `05_Richiesta appuntamento.msg` | IT | one line | none (sender = REC000035) | none: "fissare un appuntamento … chiamata … collezione di calze" | appointment request |
| `06_Order request - CLT26361.msg` | EN | paragraph + signature | subject + **signature** "CLT26361" | none: "I would like to place an order and have it delivered to …" | REC000028 **inactive**; the sender points to the same record |
| `14_Ordine.msg` | IT | one line | **none**; sender = REC000075, **blank account ID** | "9 paia di COL9983-S-BLK, 2 paia di SCK3308-XS-BEI e 4 paia di SCK3102-XS-GRY" | COL9983 is **not in the catalogue**; the other two codes are active |
| `21_Bestellung.msg` | DE | paragraph + signature | none; sender = REC000111, **blank account ID** | "7 blaue Argyle-Kniestrümpfe in Größe XS" | not a catalogue name; address numbers "697, 01701" |
| `28_Order.msg` | EN | short + signature | **signature** "CLT94259" | "1 pair of Laufsocken Marathon Pro, size L, grey" | REC000138 active; SCK1350-L-GRY active |
| `41_Bestellung_ Socken und Strümpfe.msg` | DE | paragraph + signature | none; sender = REC000126 / CLT88104 | "SCK1350-XL-BLK Laufsocken Marathon Pro, 10 Stück; SCK1142-S-BEI Damenstrümpfe Bio-Baumwolle, 5 Stück; SCK9650-XL-BLU Damen Sneaker-Socken Pastel 3er, **ein Dutzend**" | SCK9650 is **not in the catalogue**, but the name beside it is CHS6300's |
| `42_Richiesta informazioni prodotto SCK5012-S-BLU.msg` | IT | one line | none (sender = REC000085) | a valid code, but "informazioni … disponibilità, prezzo e taglie" | information request |
| `46_Commande de chaussettes.msg` | FR | paragraph + signature (GB address) | none; sender = REC000074 / CLT52504 | "CHS6100-S-GRN Yoga-Socken Anti-Rutsch, 10 pièces" · "Bamboo Ankle Warmers, chaussette taille M, beige" (no quantity) | the second item is not in the catalogue; the signature contains "1 Patel Junction" |

Patterns seen in these 10:
- **Layout:** a greeting, one order sentence, then the delivery address and/or a signature. Bodies are often a single line (01, 05, 14, 42).
- **Order verbs:** "je souhaite commander", "ich möchte … bestellen", "desidero ordinare", "I would like to order / place an order".
- **How items are written:** a code alone (14), a code in brackets after the name (01, 03), a code before the name (41, 46), or a name followed by size and colour words (01, 03, 28). Some descriptions are not catalogue names (21, 46).
- **Quantities:** before the item ("4 paires de", "9 paia di", "1 pair of", "7 blaue …"), after it (", en 8 exemplaires", ", 10 Stück", ", 10 pièces", ", ein Dutzend"), or absent (03 line 1, 46 line 2).
- **Separators:** `,`, `;`, "ainsi que", "sowie", " e " and "und".
- **Colours:** translated and inflected: rouges, rot, blaue, grey, beige.
- **Numbers that are not quantities:** street and postal numbers (01, 21), signature addresses (46), digits in product names ("3er") and digits inside codes and IDs.
- **IDs** appear in the subject, in the body sentence or only in the signature (06, 28), always as `CLT` + 5 digits.

### 2.4 Observed: ground truth (schema and value sets; per-email answers only for the 10 above)

- **Shape:** 50 rows. Columns: `file, email_type, classification, included_fields, quoted_customer_id, customer_identification, customer_registered, customer_account_id, customer_email, customer_phone, articles, delivery_address`. The cells `classification`, `included_fields`, `customer_identification`, `articles` and `delivery_address` hold JSON.
- **`email_type`:** OrderRequest 42, AppointmentRequest 6, ArticleInformationRequest 2. `classification.category`: OrderInquiry 42, Others 8.
- **`customer_identification.verification`:** verified 43, **technical_error 3**, inactive_account 2, not_found 2.
  - `case_name`: ID_MENTIONED 34, REGISTERED_ACTIVE 12, REGISTERED_EMPTY_ID 3, REGISTERED_INACTIVE 1.
  - `technical_error` occurs **exactly** on the REGISTERED_EMPTY_ID rows, i.e. a registered record with a blank account ID. That is a business outcome, and the README routes it to **`blocked`**, not `error` (D12).
- **Non-orders:** the ground truth identifies customers for non-orders too (all 6 appointments are `verified`), whereas our flowchart stops at `not_order` before the lookup.
- **`articles`:** 93 articles in 42 emails; 8 emails have none.
  - Keys: `form, exists, product_code, product_name, quantity, case, resolution`.
  - `form`: id 63, description 30. `exists`: true 75, false 18.
  - `resolution` is only `resolved` or `not_found`, never ambiguous.
  - Quantity is null 21 times and otherwise between 1 and 20.
  - **4 of the 75 `resolved` codes are inactive in products.csv**, so `resolved` does not imply `ready`.
- **No decision column.** Expected decisions in tests come from the README rules plus the ERP flags.
- **Agreement:** the ground-truth rows for the 10 emails in §2.3 agree with my independent reading in every field, e.g. 41's "ein Dutzend" = 12 and SCK9650-XL-BLU `not_found`. They were used only to confirm test literals.

### 2.5 Assumptions (not established by the data)

| # | Assumption | Where it matters |
|---|---|---|
| A1 | One catalogue unit is one listed variant. "N pairs/paires/paia/Paar/pieces/Stück/exemplaires" means quantity N, and pack products are not multiplied. | Quantities |
| A2 | A size is read only from a code or after a size word (taille, Größe, size, taglia, misura). A lone "M" in running text is not a size. | Product matching |
| A3 | A phone in a future email ends with the same 8 digits as the CSV number. That holds for these 150 customers across national, `+CC` and `(0)` forms. | Customer lookup |
| A4 | Requested items are in the body. The subject is used for classification and customer IDs only. | Extraction |
| A5 | The 0C1F sender address belongs to the customer, not to a shared mailbox. | Customer lookup |
| A6 | A product described without a code is written with its full catalogue name. Accent, case and hyphen differences are tolerated; partial or translated names are not. | Product matching |
| A7 | The 40 unseen emails resemble the 10 read: short, a single request, no quoted replies. | All extraction rules |

### 2.6 Held-out emails

Not read closely: **02, 04, 07–13, 15–20, 22–27, 29–40, 43–45, 47–50 (40 emails)**. Only the structural counts in §2.2 touched them. They are used only in build step S7 (manual sanity check, three pre-registered emails) and in test T16, which asserts contract invariants and never per-email answers.

---

## 3. Decisions (Step 2)

| # | Case | Requirement (quoted) | Behaviour | Reason | Needs my input |
|---|---|---|---|---|---|
| D1 | Quoted account ID uniquely matches an **inactive** record, but the phone or sender matches an active one | R2: "Try the next identifier if there is no unique match. Do not verify an inactive customer…" | **Block.** Status `inactive` and record = the ID's record. The cascade never falls through to the sender. | The ID produced a unique match, so the cascade stops there. Falling through would attach the order to a different account from the one the customer named. | no |
| D2 | An identifier matches several records and only one is active | R2; flowchart: "Unique, active customer with account ID?" | **Not unique.** Uniqueness counts all records, active or not, then the next identifier is tried. If none is unique: `blocked`, status `ambiguous`. | Filtering to active records to *make* a match unique would be choosing between people. There are no duplicates in the supplied ERP, so a synthetic fixture covers this (K11). | no |
| D3 | Different identifiers point to **different** customers, e.g. ID → A and sender → B, both unique | R2: "look for a customer by quoted account ID, then phone, then sender email". This sets precedence but not what to do when identifiers disagree. Brief: "Never guess a customer" | **Block**, status `conflict`. The lookup trail shows both records. An identifier that matches nobody (e.g. an unknown sender) is not a conflict. The check only runs once the chosen record would otherwise be verified, so D1 stays `inactive`. | This is the only choice that cannot attach an order to the wrong account. The alternative is "ID wins silently", a pure cascade that is about 5 lines simpler. | **yes** |
| D4 | Valid code, but the text beside it gives another size, colour or product | R3: "A successful match must identify an active product with the exact size and colour." | Line status `conflict`, `product_code: null`, decision `follow_up` | Either part may be the typo, and picking one would be a guess. | no |
| D5 | Only a family code is given, or the size or colour is missing. Do inactive variants count? | R3: "If several variants fit, leave the product unresolved instead of guessing." | Candidates are **all** variants, active or inactive, consistent with what was stated. One candidate → that variant (then `inactive` if it is inactive). More than one → `ambiguous`, with the candidate list. | "Fit" is about the customer's words, not stock. The question is moot for this catalogue (40 variants per family), so a synthetic catalogue covers it (P10). | no |
| D6 | Unknown code, but the description matches a real product (41: SCK9650-XL-BLU beside "Damen Sneaker-Socken Pastel 3er" = CHS6300) | R3: "Match each requested product against the catalog by code or description… If several variants fit, leave the product unresolved instead of guessing." | `not_found`, `product_code: null`, and a note naming the described family as a hint for a person. **Never substitute.** | The size and colour would have to be borrowed from an invalid code. | no |
| D7 | Quantity is zero, negative, a word, a unit (pairs, dozens), or a number that is not a quantity | R4: "Keep each product's quantity with that product. Preserve an omitted quantity as null; do not invent one." | See the rules below. | "ein Dutzend" occurs in email 41. Converting a defined unit is not a guess; anything less explicit stays null and leads to `follow_up`. | **yes** (scope: keep number words and dozens, or treat them as missing to save about 15 min) |
| D8 | The same product appears twice in one email | R4 | Keep both lines, each with its own quantity. Decision `follow_up` ("requested twice"). | Summing guesses intent: the second mention may be a correction. | no |
| D9 | An order mixed with an appointment or information request | R1: "A non-order must not be treated as an order." | If both kinds of keyword appear **and** the email references a product (a code or a catalogue name): `order_request`, with `other_requests` listed and the decision **capped at `follow_up`**. Otherwise the non-order category, which gives `not_order`. Table in §6.3. | A mixed email is never auto-`ready`. A meeting request that only mentions "a future order" stays a non-order. The alternatives are "non-order always wins" (drops real orders) and "order always wins" (breaks R1). | **yes** |
| D10 | An order with no recognisable product | Flowchart: "At least one product" | Verified customer and no lines → `follow_up` with `lines: []`. A segment that carries item attributes (size, colour, or a quantity with a unit) but no known product becomes a `not_found` line. | This stops an item that was silently dropped from producing `ready`. | no |
| D11 | What `not_order` and `blocked` results contain | "Return a JSON object … containing the category, customer account ID and verification status, requested lines with product code, quantity and match status, and the decision and its reason." The flowchart stops before extraction for both. | `not_order`: `category` set, `customer: null`, `lines: null`. `blocked`: the `customer` object is filled (status, IDs where known, lookup trail) and `lines: null`. Convention: `null` = stage not run, `[]` = stage ran and found nothing. | This follows the flowchart literally and still tells a person why. | no |
| D12 | Technical `error` versus a business outcome | R5: "…or `error` for a technical failure"; "Report parsing or lookup failures explicitly." | See the rules below. | `error` keeps meaning "the system failed", so `blocked` and `follow_up` can be trusted. | no (FYI: ground-truth naming) |
| D13 | Quoted ID is unknown, but the sender matches an active record | R2: "Try the next identifier if there is no unique match" | Verified by email. The unknown ID is listed in `quoted_account_ids` and in the reason. | This is the README rule as written, and an exact registered address is not a guess. | no |
| D14 | Where each kind of data is read from | No direct requirement; this is a design choice. | Account IDs and phones: subject plus the full body, including the signature. Items: the body only, cut at the signature, with delivery clauses removed. | IDs appear in signatures (06, 28); signatures and addresses are the main source of fake quantities. | no |

**D7 quantity rules:**
- A value ≤ 0 → `invalid`, with quantity `null`.
- Digits, or a number word from 1 to 12 placed directly before a unit word, give the quantity. "Pairs" count as units.
- "dozen", "Dutzend", "douzaine" or "dozzina" multiplies by 12.
- Two different stated values → `conflicting`, with quantity `null`.
- A bare number counts only if it comes directly before the product.
- Codes, names, IDs, phones, sizes, addresses and signatures are removed before quantities are read.

**D12 error rules:**
- **`error`:**
  - a missing or unreadable file, or one that is not a `.msg`;
  - a message whose subject and body are both empty;
  - an ERP CSV that is missing, lacks a column, or has an invalid boolean;
  - any unexpected exception inside a stage, reported with the stage name.
- **Never `error`:**
  - an unknown, inactive, blank-ID, ambiguous or conflicting customer → `blocked`;
  - an unknown, ambiguous, inactive or conflicting product, or a bad quantity → `follow_up`.
- **Missing sender:** not an error; the email step is skipped.
- **Ground-truth naming:** the ground truth's `technical_error` is our `blocked`, status `no_account_id`.

---

## 4. Design

### 4.1 File layout

```
D-ONE/
├── PLAN.md                  this file
├── README.md                written in S8
├── requirements.txt         extract-msg==0.58.3, pytest>=7.4
├── pytest.ini               testpaths = tests; pythonpath = .
├── .gitignore               .venv/, __pycache__/, .pytest_cache/
├── data/internship/…        supplied, never written
├── order_triage/
│   ├── __init__.py
│   ├── __main__.py          CLI
│   ├── models.py            frozen dataclasses + status string constants
│   ├── text.py              fold(): length-preserving lowercase / accent / hyphen folding
│   ├── msg_reader.py        .msg → Email
│   ├── erp.py               CSVs → Erp with lookup indexes; parse_bool; phone_key
│   ├── classify.py          subject + body → Classification
│   ├── customer.py          ID / phone finders + ID→phone→email cascade → CustomerMatch
│   ├── extract.py           body → [RequestedItem] (product mentions, size, colour, quantity)
│   ├── match.py             RequestedItem + Erp → Line
│   ├── decide.py            pure decision rules
│   └── pipeline.py          runs the stages, stops per flowchart, captures errors, builds JSON
└── tests/
    ├── conftest.py          real ERP (session fixture), synthetic ERP factory, helpers
    ├── test_erp.py  test_msg_reader.py  test_classify.py  test_customer.py
    └── test_extract.py  test_match.py  test_decide.py  test_pipeline.py
```

### 4.2 Responsibilities and key signatures

| Module | Responsibility (one each) | Key signatures |
|---|---|---|
| `models.py` | Data only, with no logic | `Email(subject: str, body: str, sender: str \| None)` (**no filename field**) · `Customer(record_id, account_id: str \| None, email, phone, is_active: bool)` · `Product(code, family, name, size, colour, is_active)` · `Classification(category: str, other_requests: tuple[str, ...])` · `LookupStep(by: str, record_ids: tuple[str, ...])` · `CustomerMatch(status, customer: Customer \| None, matched_by: str \| None, quoted_ids: tuple[str, ...], lookup: tuple[LookupStep, ...])` · `RequestedItem(text, code, family_code, name, generic: bool, size, size_raw, colour, colour_conflict: bool, quantity: int \| None, quantity_status: str)` · `Line(item, match_status, product_code, matched_by, candidates: tuple[str, ...], note)` |
| `text.py` | Folding that keeps every span index valid | `fold(s: str) -> str` (returns a string of the same length) |
| `msg_reader.py` | Open; read subject, body and the 0C1F sender; close (`try/finally`); normalise CRLF | `read_msg(path: Path) -> Email`, raising `MsgParseError` |
| `erp.py` | Load and validate CSVs with `csv.DictReader`; keep every value a `str` except an explicit bool; build indexes | `load_erp(data_dir: Path) -> Erp`, raising `ErpDataError` · `parse_bool(value: str, where: str) -> bool` · `phone_key(raw: str) -> str \| None` · `Erp.by_account_id(s) / by_phone(s) / by_email(s) -> list[Customer]` · `Erp.variants(family, size=None, colour=None) -> list[Product]` (all, including inactive) · `Erp.family_of_name(name) -> str \| None` · `Erp.product_names`, `Erp.family_prefixes` |
| `classify.py` | The keyword decision table in §6.3 | `classify(subject: str, body: str, product_names: Sequence[str], family_prefixes: Sequence[str]) -> Classification` |
| `customer.py` | Find identifiers; run the cascade; assign a status | `find_account_ids(text: str) -> list[str]` · `find_phone_numbers(text: str) -> list[str]` · `identify_customer(email: Email, erp: Erp) -> CustomerMatch` |
| `extract.py` | Order text → items, each with its own size, colour and quantity (§6.4–6.5) | `order_text(body: str) -> str` · `split_segments(text: str) -> list[str]` · `extract_items(body: str, product_names: Sequence[str], family_prefixes: Sequence[str]) -> list[RequestedItem]` |
| `match.py` | Item → exact variant or an explicit status (§6.6) | `match_item(item: RequestedItem, erp: Erp) -> Line` |
| `decide.py` | The README decision rules: pure, no I/O | `decide(classification: Classification, customer: CustomerMatch \| None, lines: list[Line] \| None) -> tuple[str, str]` (decision, reason) |
| `pipeline.py` | Run stages in order; stop at `not_order` or `blocked`; turn exceptions into `error` with the stage name; build the JSON dict (contract in §5) | `process_email(email: Email, erp: Erp) -> dict` · `process_file(path: Path, erp: Erp) -> dict` (adds `source` **after** processing) |
| `__main__.py` | CLI | `main(argv: Sequence[str] \| None = None) -> int`. `python -m order_triage PATH… [--data-dir DIR]`. One file → pretty JSON; a directory → one compact JSON object per line. Exit 0 = processed, 1 = at least one `error` result, 2 = the ERP could not be loaded. |

Each of parsing (`msg_reader`), classification (`classify`), extraction (`extract`, `customer.find_*`), ERP lookup (`erp`, `customer.identify_customer`, `match`) and decision (`decide`) can be tested alone. `extract` and `classify` take plain strings plus a vocabulary, so tests can pass a tiny list; `decide` takes plain objects.

### 4.3 Data flow

```mermaid
flowchart LR
  P[".msg path"] -->|read_msg| E["Email(subject, body, sender)"]
  E -->|classify| C{"order_request?"}
  C -- no --> N["not_order  (customer null, lines null)"]
  C -- yes --> K["identify_customer: account ID → phone → email"]
  K --> V{"status == verified?"}
  V -- no --> B["blocked  (customer filled, lines null)"]
  V -- yes --> X["extract_items(body)"]
  X --> M["match_item per item"]
  M --> D["decide"]
  D --> R["ready / follow_up"]
  P -. "exception in any stage" .-> ERR["error  (stage, type, message)"]
```

### 4.4 Guard rails built into the design

- **Filenames:** the filename never enters `Email`, and `source` is attached to the result afterwards for display only. Test T12 renames a copied file to prove this.
- **Ground truth:** no module under `order_triage/` mentions `email_ground_truth`; test G1 scans the source.
- **Runtime:** no network, no model calls, no writes. The only files written are pytest `tmp_path` copies and fixtures.
- **Error handling:** one `try/except Exception` in `process_file`, with a `stage` variable updated before each call. An error result never carries a partial decision.
- **Privacy:** the output does not echo the sender address or phone values. The lookup trail lists record IDs only.

---

## 5. Output contract

### 5.1 Fields

| Field | Type | Allowed values / meaning |
|---|---|---|
| `source` | string \| null | File name. Display only; never used for matching. |
| `category` | string \| null | `order_request`, `appointment_request`, `product_information_request`, `other`. `null` only if parsing failed. Ground-truth mapping: OrderRequest / AppointmentRequest / ArticleInformationRequest. |
| `other_requests` | string[] | Subset of `appointment_request`, `product_information_request`. Non-empty only when `category == order_request` (D9). |
| `customer` | object \| null | `null` when no lookup ran: `not_order`, or an `error` before the lookup |
| `customer.status` | string | `verified`, `inactive`, `no_account_id`, `not_found`, `ambiguous`, `conflict` |
| `customer.verified` | boolean | `true` if and only if `status == "verified"` |
| `customer.account_id` | string \| null | Account ID of the record the cascade chose. Set for `verified` and `inactive`; `null` otherwise. |
| `customer.record_id` | string \| null | That record's `record_id`. Set for `verified`, `inactive` and `no_account_id`; `null` otherwise. |
| `customer.matched_by` | string \| null | `account_id`, `phone`, `email`, or `null` when no record was chosen |
| `customer.quoted_account_ids` | string[] | Account IDs written in the email, normalised (`CLT` + 5 digits) |
| `customer.lookup` | object[] | One entry per identifier type present, in cascade order: `{"by": "account_id"\|"phone"\|"email", "record_ids": string[]}` |
| `lines` | object[] \| null | `null` when products were not extracted (`not_order`, `blocked`, or an `error` before extraction). `[]` when extraction ran and found nothing. |
| `lines[].requested_text` | string | The email text the line came from |
| `lines[].requested_code` | string \| null | Code as written (full or family only), upper-cased, even if unknown |
| `lines[].product_code` | string \| null | The exact catalogue variant identified. **Set only for `matched` and `inactive`.** |
| `lines[].match_status` | string | `matched`, `ambiguous`, `not_found`, `inactive`, `conflict` |
| `lines[].matched_by` | string \| null | `code` or `description`; `null` unless `matched` or `inactive` |
| `lines[].candidates` | string[] | For `ambiguous`: every variant that fits, active or not, in catalogue order. Otherwise `[]`. |
| `lines[].quantity` | integer \| null | ≥ 1. **Non-null if and only if `quantity_status == "stated"`.** |
| `lines[].quantity_status` | string | `stated`, `missing`, `invalid`, `conflicting` |
| `lines[].note` | string \| null | Human-readable detail, e.g. a hint for an unknown code |
| `decision` | string | `ready`, `follow_up`, `blocked`, `not_order`, `error` |
| `reason` | string | Human-readable explanation. Tests do not assert its wording. |
| `error` | object \| null | `{"stage": "parse"\|"classify"\|"customer_lookup"\|"extract"\|"match"\|"decide", "type": string, "message": string}` when `decision == "error"`, otherwise `null`. The CLI uses stage `erp_load` when the CSVs cannot be loaded. |

### 5.2 Invariants (asserted for all 50 emails by T16)

- `ready` holds only when all of these are true:
  - `customer.verified` is true;
  - `lines` is non-empty;
  - every line is `matched` with `quantity_status == "stated"`;
  - no two lines share a `product_code`;
  - `other_requests` is empty.
- `quantity != null` if and only if `quantity_status == "stated"`, and `product_code != null` if and only if `match_status` is `matched` or `inactive`.
- `not_order` implies `customer == null` and `lines == null`. `blocked` implies `customer.verified == false` and `lines == null`.

### 5.3 Examples

All values are real except the `error` example, which uses a deliberately fake file `broken.msg`. Reason texts are illustrative.

**`ready`**: `01_Commande - CLT24592.msg`
```json
{
  "source": "01_Commande - CLT24592.msg",
  "category": "order_request",
  "other_requests": [],
  "customer": {
    "status": "verified", "verified": true,
    "account_id": "CLT24592", "record_id": "REC000026", "matched_by": "account_id",
    "quoted_account_ids": ["CLT24592"],
    "lookup": [{"by": "account_id", "record_ids": ["REC000026"]},
               {"by": "email", "record_ids": ["REC000026"]}]
  },
  "lines": [
    {"requested_text": "je souhaite commander 4 paires de Kniestrümpfe Elegance (COL1200-XL-BEI)",
     "requested_code": "COL1200-XL-BEI", "product_code": "COL1200-XL-BEI",
     "match_status": "matched", "matched_by": "code", "candidates": [],
     "quantity": 4, "quantity_status": "stated", "note": null},
    {"requested_text": "des chaussettes Herrenstrümpfe Business Classic, taille S, rouges, en 8 exemplaires",
     "requested_code": null, "product_code": "SCK1024-S-RED",
     "match_status": "matched", "matched_by": "description", "candidates": [],
     "quantity": 8, "quantity_status": "stated", "note": null}
  ],
  "decision": "ready",
  "reason": "Customer CLT24592 verified by account ID; 2 of 2 lines matched to active variants with quantities.",
  "error": null
}
```

**`follow_up`**: `03_Bestellung - CLT62581.msg`
```json
{
  "source": "03_Bestellung - CLT62581.msg",
  "category": "order_request",
  "other_requests": [],
  "customer": {
    "status": "verified", "verified": true,
    "account_id": "CLT62581", "record_id": "REC000092", "matched_by": "account_id",
    "quoted_account_ids": ["CLT62581"],
    "lookup": [{"by": "account_id", "record_ids": ["REC000092"]},
               {"by": "email", "record_ids": ["REC000092"]}]
  },
  "lines": [
    {"requested_text": "ich möchte Kniestrümpfe Elegance (COL1200-XL-BEI) bestellen",
     "requested_code": "COL1200-XL-BEI", "product_code": "COL1200-XL-BEI",
     "match_status": "matched", "matched_by": "code", "candidates": [],
     "quantity": null, "quantity_status": "missing", "note": null},
    {"requested_text": "Bambussocken Allergikerfreundlich, Größe L, rot, in 3 Exemplaren",
     "requested_code": null, "product_code": "SCK9087-L-RED",
     "match_status": "matched", "matched_by": "description", "candidates": [],
     "quantity": 3, "quantity_status": "stated", "note": null}
  ],
  "decision": "follow_up",
  "reason": "Line 1 (COL1200-XL-BEI): quantity missing.",
  "error": null
}
```

**`blocked`**: `06_Order request - CLT26361.msg`
```json
{
  "source": "06_Order request - CLT26361.msg",
  "category": "order_request",
  "other_requests": [],
  "customer": {
    "status": "inactive", "verified": false,
    "account_id": "CLT26361", "record_id": "REC000028", "matched_by": "account_id",
    "quoted_account_ids": ["CLT26361"],
    "lookup": [{"by": "account_id", "record_ids": ["REC000028"]},
               {"by": "email", "record_ids": ["REC000028"]}]
  },
  "lines": null,
  "decision": "blocked",
  "reason": "Customer record REC000028 (CLT26361) is inactive; products were not extracted.",
  "error": null
}
```

**`not_order`**: `05_Richiesta appuntamento.msg`
```json
{
  "source": "05_Richiesta appuntamento.msg",
  "category": "appointment_request",
  "other_requests": [],
  "customer": null,
  "lines": null,
  "decision": "not_order",
  "reason": "Classified as appointment_request; customer and products were not looked up.",
  "error": null
}
```

**`error`**: `broken.msg`, a deliberately fake file containing the bytes `not an outlook message`
```json
{
  "source": "broken.msg",
  "category": null,
  "other_requests": [],
  "customer": null,
  "lines": null,
  "decision": "error",
  "reason": "Technical failure in stage 'parse'; nothing was decided.",
  "error": {"stage": "parse", "type": "MsgParseError",
            "message": "could not read broken.msg as an Outlook .msg file (<underlying exception>)"}
}
```

---

## 6. Matching rules

### 6.1 Normalisation

- **`fold(s)`:** applied per character. Lowercase it, strip accents (the first character of its NFKD form), and map `-`, `_` and `/` to a space. The result has **the same length** as the input, so every regex span found on folded text slices the original text. `ß` stays `ß`, so keyword lists carry both `ß` and `ss` forms.
- **Account IDs:** `\bCLT[- ]?(\d{5})\b`, case-insensitive, normalised to `CLT` + digits. These never match a product code: `CLT` is not a catalogue prefix and IDs have 5 digits, not 4.
- **Email addresses:** `strip().lower()` on both sides, then exact equality.
- **Phones:**
  - `phone_key(raw)` deletes `(0)`, keeps the digits, and returns the **last 8 digits**, or `None` if fewer than 8 remain.
  - Phone tokens in an email: `[+(]?\d[\d ()./-]{6,}\d`, within one line (no newlines), with at least 8 digits.
  - The 8-digit key was checked collision-free across the 150 customers. It is 8, not 9, because REC000036 has only 9 digits including its trunk 0: `07/ 026 21 74` and `+32 7 026 21 74` agree on 8 digits but not on 9. Exact-string comparison would fail on `+43 732 36783 777` versus `0732 36783777`. A leading `00` is never stripped (§2.1).
- **Product codes:**
  - Full codes: `\b([A-Z]{3}\d{4})-(XS|S|M|L|XL)-([A-Z]{3})\b`, case-insensitive and upper-cased, accepted when the prefix is a catalogue prefix (`Erp.family_prefixes` = SCK, CHS, COL).
  - Bare family codes: `\b(SCK|CHS|COL)\d{4}\b` not followed by `-`.
- **Product names:** each catalogue name is compiled to a regex over folded text, with `\s+` between tokens, so `Sneaker-Socken`, `Sneaker Socken` and `sneaker socken` all match. Longest names are tried first. No name is a substring of another (§2.1).

### 6.2 Customer lookup (D1, D2, D3, D13)

1. **Collect** the quoted account IDs (subject + body), the phone tokens (body) and the sender (0C1F).
2. For each identifier type **in order account ID → phone → email**, if present, collect the set of matching records (all records, active or not). Record a `lookup` step.
3. **Chosen record** = the first step with exactly one record; `matched_by` is that step. If no step has exactly one: `ambiguous` if any step matched two or more records, otherwise `not_found`.
4. If the chosen record is inactive → `inactive`. Otherwise, if its account ID is blank → `no_account_id`.
5. Otherwise, if any other step matched exactly one *different* record → `conflict` (D3).
6. Otherwise → `verified`. Every status except `verified` leads to `blocked`.

### 6.3 Classification (D9)

Keywords are matched on folded subject + body, with word-start boundaries.

| Signal | Folded patterns |
|---|---|
| Order | `command(e\|es\|er\|ons\|ez)`, `bestell\w*`, `ordin(e\|i\|are\|o\|iamo)`, `ordinazion[ei]`, `order(s\|ed\|ing)?`, `purchase` |
| Appointment | `rendez vous`, `rdv`, `reunion`, `termin\w*` (word start, so `Liefertermin` does not count), `besprechung`, `appuntament[oi]`, `riunione`, `incontro`, `appointment`, `meeting` |
| Information | `informazion[ei]`, `information(s\|en)?`, `renseignements?`, `auskunft` |
| Product reference | a full code, a bare family code or a full catalogue name |

| Order keyword | Appointment or info keyword | Product reference | Category |
|---|---|---|---|
| yes | no | any | `order_request` |
| no | yes | any | `appointment_request` (checked first), else `product_information_request` |
| yes | yes | yes | `order_request`, with `other_requests` set → decision capped at `follow_up` |
| yes | yes | no | the non-order category |
| no | no | yes | `order_request` (a bare product list) |
| no | no | no | `other` |

Price and availability words are deliberately **not** information signals: they appear in real orders and would cap them at `follow_up`.

**Known consequence.** An order phrased without any order keyword ("Please send 2 pairs of …") next to a meeting or information request falls in row 2 and becomes a non-order. That is the safe side: no order is processed automatically, and a person sees the email in the non-order queue. Tests C5 and T15 therefore phrase the mixed order with "I would like to order".

### 6.4 Product extraction

1. **`order_text(body)`:**
   - Cut everything from the first line that starts with a signature marker: `best regards`, `kind regards`, `regards`, `sincerely`, `mit freundlichen grüßen/grussen`, `freundliche grüße/grusse`, `viele grüße`, `cordialement`, `bien à vous`, `salutations`, `cordiali saluti`, `distinti saluti`, `saluti`.
   - Drop a leading greeting up to its comma: `bonjour`, `guten tag`, `hallo`, `buongiorno`, `hello`, `hi`, `dear …`.
   - Remove every delivery clause up to the end of its sentence. Phrases: `deliver(ed)? to`, `delivery (to|address)`, `ship(ped)? to`, `livrer à`, `livraison à`, `adresse de livraison`, `lieferung an`, `liefern an`, `lieferadresse`, `consegna a`, `consegnare a`, `spedire a`, `indirizzo di consegna`.
2. **`split_segments`:** hard breaks at sentence ends (`[.!?]` followed by a space or the end), `;`, newlines, and the whole-word conjunctions `and`, `as well as`, `und`, `sowie`, `et`, `ainsi que`, `e`, `ed`, `nonché`.
3. **Pieces and anchors:** split each segment at commas into pieces, then find anchors in each piece, by priority:
   - (a) a full code;
   - (b) a bare family code;
   - (c) a catalogue name;
   - (d) a generic product noun: a whole word `sock(s)`, `stocking(s)`, `tights`, `chaussette(s)`, `collant(s)`, `calze`, `calzini` or `calzettoni`, or any word ending in `socken`, `strumpf`, `strumpfe` or `strumpfhose` (folded).

   A code and a name in the same piece are **one** item: the name is kept for the consistency check. Two codes in one piece make two items.
4. **Assign pieces to items:**
   - An anchored piece starts a new item.
   - A piece without an anchor joins the previous item in the same segment, or the first item if it comes before it.
   - A segment with no anchor becomes an *unrecognised* item **only if** it contains an item attribute (a size phrase, a colour word, or a quantity with a unit). Otherwise it is ignored (greetings, "Merci", "Meine Kundennummer ist CLT62581").
5. **Read attributes per item:** first blank the spans of codes, catalogue names, account IDs, phone tokens and size phrases, so `Schwarz M`, `3er`, `20 DEN`, `1024` and `CLT24592` cannot be misread. Then read:
   - **Size:** `(taille|size|größe|grosse|groesse|taglia|misura|gr\.)\s*:?\s*([a-z0-9/]{1,5})`. The value is upper-cased. XS, S, M, L and XL are sizes; any other value is kept in `size_raw` and leads to `not_found`.
   - **Colour:** multi-word phrases first, and two different colours set `colour_conflict`.
     - Black: `black`, `schwarz(e|en|er|es)?`, `noir(e|s|es)?`, `ner(o|a|i|e)`
     - White: `white`, `weiss/weiß(e|en|er|es)?`, `blanc(he|s|hes)?`, `bianc(o|a|hi|he)`
     - Grey: `gr(e|a)y`, `grau(e|en|er|es)?`, `gris(e|es)?`, `grigi(o|a|e)?`
     - Navy: `navy( blue)?`, `bleu marine`, `blu (navy|marino)`, `marineblau(e|en|er|es)?`, `marine`
     - Beige: `beige(s)?`
     - Red: `red`, `rot(e|en|er|es)?`, `rouge(s)?`, `ross(o|a|i|e)`
     - Blue: `blue`, `blau(e|en|er|es)?`, `bleu(e|s|es)?`, `blu`
     - Green: `green`, `grün(e|en|er|es)?`, `vert(e|s|es)?`, `verd(e|i)`
   - **Quantity:** §6.5.

### 6.5 Quantities: how each stays attached to its product

1. **One item's text only.** A quantity is read only from the pieces assigned to that item (§6.4 step 4), never from the whole email, another item, the signature or a delivery clause.
2. **Explicit forms win.** Search the blanked item text for:
   - `N unit`, where unit is one of `pair(s)`, `paire(s)`, `paio`, `paia`, `paar(e)`, `piece(s)`, `pièce(s)`, `pezzo`, `pezzi`, `stück`, `stk`, `pcs`, `exemplaire(s)`, `exemplar(e|en)`, `esemplar(e|i)`, `unit(s)`, `unité(s)`, `einheit(en)`, `pack(s)`, `packung(en)` or `confezion(e|i)`;
   - a number word from 1 to 12 followed by a unit;
   - `[N | number word | a/ein/un/una] dozen|dutzend|douzaine(s)|dozzina|dozzine`, which gives ×12;
   - `N x`, `x N` or `×N`;
   - `qty|quantity|quantité|quantità|menge|anzahl : N`.

   Number words: one–twelve, ein/eine/einen/einem–zwölf, un/une–douze, un/uno/una–dodici. They count only directly before a unit or dozen word.
3. **Otherwise a bare integer before the anchor.** It must sit in the anchor's own piece (e.g. "7 blaue Argyle-Kniestrümpfe", "order 3 Laufsocken Marathon Pro"). Bare numbers after the anchor never count.
4. **Status:**
   - no value → `missing`;
   - one distinct value → `stated` if ≥ 1, otherwise `invalid`;
   - several distinct values → `conflicting`.

   Only `stated` keeps the number (contract invariant).

### 6.6 Product matching (D4, D5, D6)

1. **Full code given.** Look up the exact code.
   - Unknown code → `not_found` (note: "description names CHS6300 …" if a catalogue name is also present).
   - Known code → check every other stated attribute: a name of another family, a stated size or colour that differs, or a colour conflict → `conflict`.
   - Otherwise `matched` if active, `inactive` if not. `product_code` is the code and `matched_by` is `code`.
2. **Otherwise a family** from the bare family code or the catalogue name. If both are present and disagree → `conflict`. If neither is present (generic noun or unrecognised) → `not_found`. An unsupported `size_raw` or a colour conflict → `not_found` / `conflict`. Then:
   - Candidates = `Erp.variants(family, size, colour)`, **including inactive variants**.
   - 0 candidates → `not_found`.
   - More than one → `ambiguous`, with `candidates` and `product_code: null`.
   - Exactly one → `matched` or `inactive`, with `matched_by` set to `description`.
3. There is no fuzzy matching, no partial-name matching and no "closest" variant.

---

## 7. Alternatives considered

| Alternative | Trade-off | Why not chosen |
|---|---|---|
| **LLM extraction** (API or local model) behind an interface, mocked in tests | It handles free phrasing and new languages far better. | The README requires that no model calls are needed to run the prototype or tests. Output is non-deterministic and harder to verify, and it would need credentials or a heavy local install. It is the natural next step **behind** the same ERP verification (§12). |
| **Fuzzy matching** (difflib or rapidfuzz) of descriptions to catalogue names | It would catch typos and partial names. | A similarity threshold picks a "closest" product, which is exactly the guessing the README forbids, and thresholds are hard to justify in an interview. We use exact normalised names plus explicit size and colour instead. |
| **Mocked extraction**: hand-transcribed JSON items per email, with real lookup and decision | Fastest and fully deterministic; the README allows it. | It would not show the prototype reading a real email. **Kept as the fallback** if S4 overruns: transcribe items for the test emails and document them as mocked. |
| **pandas** for the CSVs | Concise loading. | Type inference risks: phones as numbers, lost leading zeros, the `"false"` string. It is also a heavy dependency; `csv.DictReader` gives strings by default. |
| **Pure cascade without conflict detection** (D3) | About 5 lines simpler and closer to the literal README wording. | It can verify the account in the ID even when the sender is a different registered customer. Kept as the option if you reject D3. |
| **Subject-only classification** | The subjects in this dataset alone separate 42/6/2 types. | Too brittle for real mail; body keywords are cheap. |

---

## 8. Test plan

### 8.1 Conventions

- **Command:** `python -m pytest -q`. It runs offline with no credentials; the only file it writes is under pytest's `tmp_path`.
- **Literal values:** every expected value is a literal. Tests never compute expectations with the code under test (no `expected = erp.by_account_id(...)`).
- **Real data:** most tests use the **real ERP** (a session fixture `erp`) and supplied emails read from `data/internship/emails/` (read-only).
- **Synthetic emails:** built with `make_email(body, subject="Order", sender=...)`. Senders that are deliberately fake use `@example.com`.
- **Synthetic ERP:** written to `tmp_path` by a conftest factory and labelled synthetic in its docstring. All values are deliberately fake and absent from the real data:
  - `customers.csv`: `SYN000001,CLT00001,…,first.synthetic@example.com,+41 44 000 00 01,…,true` and `SYN000002,CLT00002,…,second.synthetic@example.com,044 000 00 01,…,false`. The two phones share the key `40000001`.
  - `products.csv`: `TST0001-M-BLK` "Synthetic Socks One" (active), `TST0001-L-BLK` "Synthetic Socks One" (**inactive**), `TST0002-S-RED` "Synthetic Socks Two" (active).
- **Ground truth in tests:** only T2 reads `email_ground_truth.csv`, to prove that T1's literals equal the ground truth. G1 proves the package never reads it.
- **Priority:** **core** tests are needed for the README's required areas; **extra** tests are cut first if time runs short.

### 8.2 End-to-end anchor: `01_Commande - CLT24592.msg`

| Field | Expected literal (T1) | Ground-truth row `01_Commande - CLT24592.msg` | ERP row |
|---|---|---|---|
| decision | `ready` | (no decision column) derived: verified + 2 resolved lines, both active, both with quantities | — |
| customer | `CLT24592`, `REC000026`, verified, `matched_by="account_id"` | `customer_account_id="CLT24592"`, `verification="verified"`, `case_name="ID_MENTIONED"` | `customers.csv` line 28: `REC000026,CLT24592,Beatrice,Pesendorfer,beatrice.pesendorfer@hotmail.de,+43 732 36783 777,…,true` |
| line 1 | `COL1200-XL-BEI`, quantity `4`, `matched`, by `code` | `{"form":"id","product_code":"COL1200-XL-BEI","quantity":4,"exists":true,"resolution":"resolved"}` | `products.csv` line 478: `COL1200-XL-BEI,Kniestrümpfe Elegance,Damen,Collant,XL,Beige,14.0,4005,131,SUP591,true` |
| line 2 | `SCK1024-S-RED`, quantity `8`, `matched`, by `description` | `{"form":"description","product_code":"SCK1024-S-RED","quantity":8,"exists":true,"resolution":"resolved"}` | `products.csv` line 15: `SCK1024-S-RED,Herrenstrümpfe Business Classic,Herren,Socks,S,Red,8.9,416,73,SUP749,true` |

Email 01 is the anchor because one email exercises code and description matching, a quantity before the product and one after it, an ID in the subject and body, and address numbers that must be ignored.

### 8.3 Tests

**`tests/test_erp.py`**

| ID / name | Requirement | Input | Expected (literal) | Bug it catches | Priority |
|---|---|---|---|---|---|
| E1 `test_loads_every_record` | Data loading | real ERP | 150 customers, 1,200 products, 30 families | Line-splitting the CSV (7 multi-line streets) | core |
| E2 `test_active_flags_parsed_explicitly` | README: booleans; R2 | REC000028, SCK1024-XS-BEI, SCK1024-M-BLK | `False`, `False`, `True`; exactly 1 inactive customer and 108 inactive products | `bool("false") == True` | core |
| E3 `test_invalid_boolean_rejected` | error path | synthetic customers.csv with `is_active` = `yes`, then `""` | `ErpDataError` naming the file and row | Silent defaulting of bad flags | extra |
| E4 `test_ids_and_phones_stay_strings` | README: IDs and phones as strings | REC000075, REC000026 | `account_id is None`, `phone == "0472269495"`; `phone == "+43 732 36783 777"` | `int()` conversion, lost leading zero | core |
| E5 `test_phone_key_matches_formats` | R2 phone | pairs: a real CSV phone and the same number rewritten by hand in another format | `phone_key("+43 732 36783 777") == phone_key("0732 36783777") == "36783777"`; `phone_key("07/ 026 21 74") == phone_key("+32 7 026 21 74") == "70262174"`; `phone_key("+41 (0)48 641 39 53") == phone_key("048 641 39 53")`; `phone_key("12345") is None` | Exact-string compare; a 9-digit suffix (fails REC000036) | core |

**`tests/test_msg_reader.py`**

| ID / name | Requirement | Input | Expected | Bug it catches | Priority |
|---|---|---|---|---|---|
| M1 `test_reads_subject_body_sender` | README: parse `.msg`, 0C1F sender | `01_Commande - CLT24592.msg` | subject `"Commande - CLT24592"`; sender `"beatrice.pesendorfer@hotmail.de"`; body starts `"Bonjour, je souhaite commander 4 paires"` | Using `msg.sender`, which is the display name `"Beatrice Pesendorfer"` | core |
| M2 `test_unreadable_file_raises_parse_error` | error path | `tmp_path/"broken.msg"` (fake bytes `not an outlook message`); a missing path | `MsgParseError` in both cases | Crashing, or returning an empty email | core |

**`tests/test_classify.py`**

| ID / name | Requirement | Input | Expected | Bug it catches | Priority |
|---|---|---|---|---|---|
| C1 `test_order_keywords` | R1 | text of 01 and of 06 ("place an order") | `order_request` | Missing language keywords | extra |
| C2 `test_appointment_is_not_order` | R1, area 5 | text of 05 | `appointment_request`, `is_order` False | Defaulting to order | core |
| C3 `test_info_request_with_valid_code_is_not_order` | R1, area 5 | text of 42 (contains SCK5012-S-BLU) | `product_information_request` | "Contains a code ⇒ order" | core |
| C4 `test_meeting_about_future_order_is_not_order` | R1, D9 | "Could we schedule a meeting to discuss a future order?" | `appointment_request` | "Order keyword always wins" | extra |
| C5 `test_mixed_order_and_appointment` | R1, D9 | "I would like to order 2 pairs of SCK1024-M-BLK. Could we also schedule a meeting next week?" | `order_request`, `other_requests == ("appointment_request",)` | Dropping the secondary request | core |
| C6 `test_product_list_is_order_smalltalk_is_other` | R1 | "2 pairs of SCK1024-M-BLK please." / "Thank you for the quick delivery." | `order_request` / `other` | Over- or under-triggering | extra |

**`tests/test_customer.py`** (real ERP unless marked)

| ID / name | Requirement | Input (body / sender) | Expected | Bug it catches | Priority |
|---|---|---|---|---|---|
| K1 `test_find_account_ids` | R2 | "Mon numéro client est CLT24592." / "clt-24592" / "SCK1024-M-BLK" | `["CLT24592"]` / `["CLT24592"]` / `[]` | Product codes or partial digits read as IDs | extra |
| K2 `test_verified_by_account_id` | area 1 | "… CLT24592" / beatrice.pesendorfer@hotmail.de | `verified`, `CLT24592`, `REC000026`, `account_id` | Wrong customer | core |
| K3 `test_unknown_customer_not_verified` | area 2 | "… CLT00000" (fake) / unknown.sender@example.com (fake) | `not_found`, `verified` False, `account_id` None | Falling back to some record | core |
| K4 `test_inactive_customer_not_verified` | area 2 | "… CLT26361" / bram.smith@hotmail.com | `inactive`, `verified` False, `REC000028`, `CLT26361` | Ignoring `is_active` (B1) | core |
| K5 `test_record_without_account_id_not_verified` | R2 | no ID / henri.seguin@gmail.com | `no_account_id`, `REC000075`, `account_id` None | Verifying blank-ID records | core |
| K6 `test_inactive_id_does_not_fall_through` | D1 | "… CLT26361" / beatrice.pesendorfer@hotmail.de | `inactive`, `REC000028`, **never** `REC000026`/`CLT24592` | Falling through to the active sender | core |
| K7 `test_conflicting_identifiers_block` | D3 | "… CLT24592" / victor.fellner@vtxnet.ch (REC000138, CLT94259) | `conflict`, `verified` False, `account_id` None | Silently picking one customer | core |
| K8 `test_phone_used_when_no_account_id` | R2 phone | "Tel. 0732 36783777" (REC000026's `+43 732 36783 777` rewritten in national format by hand) / unknown.sender@example.com | `verified`, `CLT24592`, `REC000026`, `phone` | Skipping the phone step, or exact-format compare | core |
| K9 `test_unknown_sender_is_not_a_conflict` | D3 | "… CLT24592" / unknown.sender@example.com | `verified`, `CLT24592` | Over-blocking | extra |
| K10 `test_sender_email_case_insensitive` | R2 | no ID / `Beatrice.Pesendorfer@Hotmail.de` | `verified`, `REC000026`, `email` | Case-sensitive compare | extra |
| K11 `test_duplicate_identifier_is_not_unique` (synthetic ERP) | D2 | "Tel. +41 44 000 00 01" / (a) nobody@example.com, (b) first.synthetic@example.com | (a) `ambiguous`, `verified` False; (b) `verified`, `CLT00001`, `email` | "Only one active ⇒ unique" | extra |

**`tests/test_extract.py`** (bodies of supplied emails where named; vocabulary from the real ERP)

| ID / name | Requirement | Input | Expected (code or name, size, colour, quantity, status) | Bug it catches | Priority |
|---|---|---|---|---|---|
| X1 `test_codes_with_quantity_before` | R4 | body of `14_Ordine.msg` | `[("COL9983-S-BLK", 9), ("SCK3308-XS-BEI", 2), ("SCK3102-XS-GRY", 4)]` | Mis-splitting " e " lists; shifted quantities | core |
| X2 `test_quantity_before_and_after` | R4 | body of 01 | item 1: code `COL1200-XL-BEI`, quantity `4`; item 2: name `Herrenstrümpfe Business Classic`, `S`, `Red`, quantity `8`; exactly 2 items | Nearest-number or swapped attachment (B3); address "49, 6788" or `CLT24592` read as quantities | core |
| X3 `test_missing_quantity_not_borrowed` | R4, area 4 | body of 03 | item 1: `COL1200-XL-BEI`, quantity `None`, `missing`; item 2: `Bambussocken Allergikerfreundlich`, `L`, `Red`, `3` | Borrowing the next item's 3 | core |
| X4 `test_unit_words_and_dozen` | R4, D7 | body of 41 | codes `[SCK1350-XL-BLK, SCK1142-S-BEI, SCK9650-XL-BLU]`, quantities `[10, 5, 12]` | Ignoring "ein Dutzend"; `3er` read as quantity | core |
| X5 `test_signature_and_unknown_description` | R3, R4, D10 | body of 46 | 2 items: (`CHS6100-S-GRN`, `10`); (no code, no name, generic, `M`, `Beige`, `None`) | "1 Patel Junction" read as quantity; dropping the unknown item | core |
| X6 `test_words_inside_name_are_not_attributes` | R3 | "3 paires de Kompressionsstrümpfe Schwarz M, taille L, rouge" | name `Kompressionsstrümpfe Schwarz M`, `L`, `Red`, `3` | Reading `Schwarz M` as colour and size | extra |
| X7 `test_digits_inside_name_are_not_quantities` | R4 | "Damen Feinstrümpfe 20 DEN, taille M, noir" | quantity `None`, `missing` | `20` read as quantity | extra |
| X8 `test_zero_and_conflicting_quantities` | D7 | "0 paires de SCK1024-M-BLK" / "2 paires de SCK1024-M-BLK, en 3 exemplaires" | `None`, `invalid` / `None`, `conflicting` | Accepting 0; picking one of two values | extra |
| X9 `test_order_without_products` | D10 | body of 06 | `[]` | Address numbers creating items | extra |
| X10 `test_unrecognised_item_is_kept` | D10 | "2 pairs of Merino hiking socks, size M, black" | 1 item, no code, no name, generic, `M`, `Black`, `2` | Silently dropping unknown items, which causes a false `ready` | core |

**`tests/test_match.py`** (real ERP unless marked)

| ID / name | Requirement | Input item | Expected | Bug it catches | Priority |
|---|---|---|---|---|---|
| P1 `test_exact_code_matched` | area 1 | code `SCK1024-M-BLK` | `matched`, `product_code == "SCK1024-M-BLK"`, `code` | Code lookup broken | core |
| P2 `test_unknown_code_not_found` | area 3 | code `COL9983-S-BLK` (not in catalogue) | `not_found`, `product_code` None | Accepting unknown codes | core |
| P3 `test_inactive_variant_not_accepted` | R3 | code `SCK1024-XS-BEI` | `inactive`, `product_code == "SCK1024-XS-BEI"` | Ignoring the product `is_active` | core |
| P4 `test_description_resolves_exact_variant` | R3, wrong variant | name `Herrenstrümpfe Business Classic`, `S`, `Red` | `product_code == "SCK1024-S-RED"` (equality, not prefix) | Wrong variant of the right product | core |
| P5 `test_missing_size_is_ambiguous` | R3, area 3, README example | name `Herrenstrümpfe Business Classic`, `Black` | `ambiguous`; candidates `== ("SCK1024-XS-BLK","SCK1024-S-BLK","SCK1024-M-BLK","SCK1024-L-BLK","SCK1024-XL-BLK")`; `product_code` None | First variant wins (B2) | core |
| P6 `test_missing_colour_counts_inactive` | D5 | name `Laufsocken Marathon Pro`, `L` | `ambiguous`; 8 candidates including `SCK1350-L-RED` (inactive) | Ignoring inactive variants when judging ambiguity | extra |
| P7 `test_code_contradicted_by_text` | D4 | code `COL1200-XL-BEI` + size `M` | `conflict`, `product_code` None | Trusting one half silently | extra |
| P8 `test_unknown_code_not_replaced_by_name` | D6 | code `SCK9650-XL-BLU` + name `Damen Sneaker-Socken Pastel 3er` | `not_found`, `product_code` None (**not** `CHS6300-XL-BLU`) | Substituting a guessed variant | core |
| P9 `test_family_code_only_is_ambiguous` | D5 | family code `SCK1024` | `ambiguous`, 40 candidates | Picking a default variant | extra |
| P10 `test_single_variant_and_inactive_in_ambiguity` (synthetic catalogue) | D5 | name `Synthetic Socks One`, `Black`; name `Synthetic Socks Two` | `ambiguous` `("TST0001-M-BLK","TST0001-L-BLK")`; `matched` `TST0002-S-RED` | "Only one active ⇒ unique" | extra |
| P11 `test_misleading_name_resolves_stated_variant` | R3, wrong variant | name `Kompressionsstrümpfe Schwarz M`, `L`, `Red` | `product_code == "CHS2201-L-RED"` (not `CHS2201-M-BLK`) | Size and colour taken from the name | extra |
| P12 `test_generic_item_not_found` | D10 | the item from X10 | `not_found`, `product_code` None | Guessing a family from a generic word | extra |

**`tests/test_decide.py`** (pure; plain `Classification`, `CustomerMatch` and `Line` objects)

| ID / name | Requirement | Input | Expected | Bug it catches | Priority |
|---|---|---|---|---|---|
| DE1 `test_ready_only_when_everything_valid` | R5 | verified, 2 matched lines with stated quantities | `ready` | Over-strict gate | core |
| DE2 `test_follow_up_for_unresolved_line` (parametrised) | R3, R5 | one line `ambiguous` / `not_found` / `inactive` / `conflict` | `follow_up` | `ready` with unresolved products | core |
| DE3 `test_follow_up_for_bad_quantity` (parametrised) | R4, R5 | `missing` / `invalid` / `conflicting` | `follow_up` | `ready` without quantities | core |
| DE4 `test_follow_up_without_lines` | D10 | verified, `lines=[]` | `follow_up` | `ready` with nothing ordered | core |
| DE5 `test_follow_up_for_duplicate_product` | D8 | two lines `SCK1024-M-BLK` | `follow_up` | Silent merge or sum | extra |
| DE6 `test_follow_up_for_mixed_request` | D9 | `other_requests=("appointment_request",)` | `follow_up` | Auto-ready mixed email | extra |
| DE7 `test_blocked_for_unverified_customer` (parametrised) | R2, R5 | statuses `inactive`, `no_account_id`, `not_found`, `ambiguous`, `conflict` | `blocked` | Unverified customer reaching `ready` | core |
| DE8 `test_not_order_for_non_orders` (parametrised) | R1 | `appointment_request`, `product_information_request`, `other` | `not_order` | Non-order processed | core |

**`tests/test_pipeline.py`** (whole pipeline, real ERP)

| ID / name | Requirement | Input | Expected | Bug it catches | Priority |
|---|---|---|---|---|---|
| T1 `test_email_01_ready` | area 1 + area 4 (two quantities) | `01_Commande - CLT24592.msg` | `ready`; customer `CLT24592` / `REC000026` / verified / `account_id`; lines **exactly** `[("COL1200-XL-BEI", 4, "matched"), ("SCK1024-S-RED", 8, "matched")]` | Wrong customer, wrong variant, swapped quantities | core |
| T2 `test_email_01_literals_match_ground_truth` | README: "checked against the supplied ground truth" | ground-truth row for 01 (tests only) | ground-truth account `"CLT24592"`; `[(code, quantity)] == [("COL1200-XL-BEI", 4), ("SCK1024-S-RED", 8)]`; both `exists` and `resolved` | A literal in T1 drifting from the ground truth | core |
| T3 `test_email_03_missing_quantity` | area 4 | `03_Bestellung - CLT62581.msg` | `follow_up`; `CLT62581`/`REC000092`; `[("COL1200-XL-BEI", None, "missing"), ("SCK9087-L-RED", 3, "stated")]` | Invented or borrowed quantity | core |
| T4 `test_email_06_inactive_blocked` | area 2 | `06_Order request - CLT26361.msg` | `blocked`; `inactive`; `REC000028`; `verified` False; `lines` None | Ignoring the active flag (B1) | core |
| T5 `test_email_14_no_account_id_blocked` | R2 | `14_Ordine.msg` | `blocked`; `no_account_id`; `REC000075`; `lines` None | Verifying a blank-ID record | core |
| T6 `test_email_05_appointment_not_order` | area 5 | `05_Richiesta appuntamento.msg` | `not_order`; `appointment_request`; `customer` None; `lines` None | Appointment processed as order | core |
| T7 `test_email_42_information_not_order` | area 5 | `42_Richiesta informazioni prodotto SCK5012-S-BLU.msg` | `not_order`; `product_information_request`; `customer` None; `lines` None | Code in an info request processed as order | core |
| T8 `test_readme_example_two_units_ready` | README example | `make_email("Hello, I would like to order 2 pairs of SCK1024-M-BLK. My customer number is CLT24592.", sender="beatrice.pesendorfer@hotmail.de")` | `ready`; `[("SCK1024-M-BLK", 2, "matched")]`; `CLT24592` | Basic path broken | core |
| T9 `test_readme_example_without_size_follow_up` | README example, area 3 | same, with "2 pairs of Herrenstrümpfe Business Classic in black" | `follow_up`; line `ambiguous`, `product_code` None, quantity `2`, 5 candidates as in P5 | Guessing a size (B2) | core |
| T10 `test_unknown_and_known_products_keep_quantities` | areas 3 + 4 | "Please send 3 pairs of COL9983-S-BLK and 2 pairs of SCK1024-M-BLK. Customer number CLT24592." | `follow_up`; `[(None, 3, "not_found"), ("SCK1024-M-BLK", 2, "matched")]` | Unknown product accepted; quantities swapped (B3) | core |
| T11 `test_inactive_product_not_ready` | R3 | "I would like to order 2 pairs of SCK1024-XS-BEI. Customer number CLT24592." | `follow_up`; `inactive`; `product_code == "SCK1024-XS-BEI"` | Inactive product accepted | extra |
| T12 `test_filename_is_ignored` | README: no filenames | copy of 01 saved as `tmp_path/"CLT99999 - Ordine.msg"` (fake name) | identical result to T1, still `CLT24592` | Reading IDs from the filename | core |
| T13 `test_corrupt_msg_is_error` | error path | `tmp_path/"broken.msg"` (fake) | `error`; `error.stage == "parse"`; `customer` None; `lines` None | Crash, or a business decision on garbage | core |
| T14 `test_stage_exception_is_error_not_ready` | error path | email 01 with `order_triage.pipeline.match_item` monkeypatched to raise `RuntimeError("boom")` | `error`; `error.stage == "match"`; `lines` None | Swallowed exception, or a partial `ready` | core |
| T15 `test_mixed_request_never_ready` | D9 | "I would like to order 2 pairs of SCK1024-M-BLK. Could we also schedule a meeting next week? Customer number CLT24592." | `follow_up`; line `matched`, `2`; `other_requests == ["appointment_request"]` | Auto-ready mixed request | extra |
| T16 `test_contract_invariants_on_all_supplied_emails` | §5.2 safety | all 50 `.msg` files | no `error`; every invariant in §5.2 holds. **No per-email answers asserted.** | Contract drift; crashes on unseen phrasing | core |
| T17 `test_cli_prints_json` | README: "Provide a command…" | `main(["data/internship/emails/01_Commande - CLT24592.msg"])` + `capsys` | exit code 0; stdout parses as JSON with `decision == "ready"` | Broken entry point | extra |
| G1 `test_package_never_reads_ground_truth` | README: ground truth not an input | text of `order_triage/*.py` | `"email_ground_truth"` does not occur | Accidental use of ground truth | core |

**Totals:** 49 core and 23 extra test functions; parametrisation adds a few cases.

**Checks that fail on a wrong customer:**
- T1, K2, K8: exact `CLT24592` / `REC000026`.
- K6: never `REC000026`.
- K7: `conflict`.

**Checks that fail on a wrong variant of the right product:**
- T1: exact codes.
- P4: `SCK1024-S-RED`.
- P11: `CHS2201-L-RED`.
- P5, T9: `ambiguous`, not one of five `SCK1024-*-BLK`.
- P8: not `CHS6300-XL-BLU`.

### 8.4 Deliberate bugs (run in S6; revert with `git checkout -- order_triage/`)

| Bug | Change | Tests that must fail |
|---|---|---|
| **B1: ignore the active flag** | In `customer.identify_customer`, delete the `if not chosen.is_active` branch | K4, K6, T4 |
| **B2: first matching variant wins** | In `match.match_item`, return the first candidate as `matched` instead of `ambiguous` | P5, T9 (+ P6, P9, P10 if built) |
| **B3: swap quantities between items** | In `extract.extract_items`, reverse the list of quantities before assigning them to items | X2, X3, T1, T3, T10 |
| B4 (optional): truthy booleans | In `erp.load_erp`, `is_active = bool(row["is_active"])` | E2, K4, T4, P3 |

If a bug survives, the suite has a gap: add a test, then re-run.

---

## 9. Build order

The total build is **5 h 00 min, including your per-step review (about 5–10 min each)**, plus 60 min of buffer, which makes 6 h. Each step is test-first: the agent writes that step's §8 tests with the literal values, shows them failing, then implements. **You check the expected values against the data (§10) before accepting.** Commit after each step: `git add -A && git commit -m "S<n>: …"`.

| Step | Time (end) | Work, with agent prompt (paraphrase) | Command | Observable result = done |
|---|---|---|---|---|
| **S0** Setup | 15 min (0:15) | `git init`; `python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt`; skeleton, `pytest.ini`, `.gitignore`; data checksum (§10) | `python -m pytest -q` | Prints "no tests ran" (exit code 5); `python -c "import extract_msg"` succeeds |
| **S1** ERP + reader | 35 min (0:50) | "Implement S1 of PLAN.md: models, `text.fold`, `erp.py`, `msg_reader.py`. Write E1, E2, E4, E5, M1, M2 first with the literals from §8; stdlib `csv` only; `parse_bool` raises on anything but true/false; close every message; never write to `data/`." | `python -m pytest tests/test_erp.py tests/test_msg_reader.py -q` | 6 passed (7 with E3) |
| **S2** Email 01 end to end | 65 min (1:55) | "Write T1, T2, G1 and X2 first. Then implement the minimal `classify`, `identify_customer` (ID + email), `extract` (codes, names, size, colour, quantity rules for the patterns in email 01), `match`, `decide`, `pipeline` and the CLI until they pass. Follow §5 and §6 exactly." | `python -m order_triage "data/internship/emails/01_Commande - CLT24592.msg"` | Prints the `ready` JSON from §5.3 (`CLT24592`, `REC000026`, `COL1200-XL-BEI` ×4, `SCK1024-S-RED` ×8); T1, T2, G1, X2 pass |
| **S3** Customer safety | 30 min (2:25) | "Implement §6.2 fully: phone step, all statuses, conflict rule. Tests K2–K8 first (+ K1, K9–K11 if time), then T4, T5." | `python -m pytest tests/test_customer.py -q`; CLI on `"…/06_Order request - CLT26361.msg"` and `"…/14_Ordine.msg"` | 06 → `blocked`/`inactive`/`REC000028`; 14 → `blocked`/`no_account_id`/`REC000075` |
| **S4** Product and quantity safety | 60 min (3:25) | "Complete §6.4–6.6: segments, anchors, unrecognised items, blanking, quantity rules, number words and dozens, ambiguity, conflict, inactive. Tests X1, X3–X5, X10, P1–P5, P8, DE1–DE4, DE7, T3, T8–T10 first, then the extras." | `python -m pytest -q`; CLI on `"…/03_Bestellung - CLT62581.msg"` and `"…/41_Bestellung_ Socken und Strümpfe.msg"` | 03 → `follow_up` (quantity `null` + `3`); 41 → `follow_up` with quantities 10, 5, 12 and `SCK9650-XL-BLU` `not_found` |
| **S5** Non-orders, mixed, errors | 25 min (3:50) | "Finish §6.3 and the D9 cap; error capture with stage names; CLI directory mode. Tests C2, C3, C5, DE8, T6, T7, T12–T14, T16 first." | CLI on `"…/05_Richiesta appuntamento.msg"`; `printf 'not an outlook message' > /tmp/broken.msg && python -m order_triage /tmp/broken.msg` | 05 → `not_order` with `customer: null`; broken → `error`, stage `parse`, exit code 1 |
| **S6** Mutation checks | 15 min (4:05) | You apply B1–B3 by hand, one at a time (the agent may suggest the edits, **you** run the tests) | `python -m pytest -q` after each; `git checkout -- order_triage/` | Each bug fails the tests listed in §8.4; `git status` clean afterwards. Note the output for the README. |
| **S7** Unseen-email sanity check | 20 min (4:25) | No agent. Run everything; read three pre-registered unseen emails (`10_Order request - CLT21915.msg`, `22_Commande.msg`, `35_Bestellung.msg`) | `python -m order_triage data/internship/emails > ~/d-one-run.jsonl` then `python -c "import json,collections; print(collections.Counter(json.loads(l)['decision'] for l in open('$HOME/d-one-run.jsonl')))"` | 50 results, 0 `error`. For each of the three, your expectation is written down **before** looking and compared with the output and the ground-truth row. Mismatches are listed as limitations; only general bugs are fixed, each with a new synthetic test. |
| **S8** README + rehearsal | 35 min (5:00) | "Draft the README from §11." You fill in the placeholders and rehearse the demo. | Fresh shell: README commands verbatim; `python -m pytest -q`; `sha256sum -c ~/d-one-data.sha256` | All tests pass; every data file reports `OK`; README complete |
| Buffer | 60 min (6:00) | Overruns and your extra review | | |

**Get one email working early:** email 01 runs end to end at about 1:55, so everything after that is hardening.

**What to cut first if running late** (savings in brackets):
1. Number words and dozens: treat them as `missing` (~15 min).
2. The extra tests (~30 min; core coverage stays).
3. The D9 tie-break: use "order keyword wins, cap at `follow_up`" (~5 min).
4. CLI directory mode, with S7 shortened to the three emails (~10 min).
5. If S4 is still not done at 3:45: switch the not-yet-working emails to **mocked extraction** (transcribed items in `tests/fixtures/*.json`, real lookup and decision), documented as mocked in the README (§7).

**Never cut:** the five required test areas, T1/T2, the error tests, S6 and the README.

If your 6 h also counts this planning session, apply cuts 1–3 up front.

---

## 10. Your review checkpoints

All commands run from the repository root and are read-only on `data/`.

| After | What to check yourself | Against | Command |
|---|---|---|---|
| S0 | Data baseline recorded; `.venv` ignored | all 56 files under `data/internship` | `find data/internship -type f -print0 \| sort -z \| xargs -0 sha256sum > ~/d-one-data.sha256` · `git status` |
| S1 | `parse_bool` contains no `bool(<string>)`. Loaded counts equal the CSV counts. Phones and IDs stay strings. M1 asserts the **address**, not the display name. | REC000028; the 108 `false` products; REC000075 | `grep -n "CLT26361" data/internship/erp/customers.csv` (ends `,false`) · `grep -c ",false$" data/internship/erp/products.csv` → `108` · `grep -n "^REC000075," data/internship/erp/customers.csv` (blank 2nd field, phone `0472269495`) |
| S2 | Every value in the CLI output matches the rows by hand. T1 asserts the **whole** line list with `==`, not `in` or `startswith`. T2 is the only test that reads the ground truth. | §8.2 rows | `grep -n "CLT24592" data/internship/erp/customers.csv` · `grep -nE "^(COL1200-XL-BEI\|SCK1024-S-RED)," data/internship/erp/products.csv` · `grep "^01_" data/internship/email_ground_truth.csv` · `grep -rn "ground_truth" order_triage/` → nothing |
| S3 | Each K-test literal is correct. The cascade code reads like README R2. Fake IDs really are absent. | REC000028, REC000075, REC000138 | `grep -nE "^REC0000(28\|75),\|^REC000138," data/internship/erp/customers.csv` · `grep -c "CLT00000" data/internship/erp/customers.csv` → `0` |
| S4 | Candidate tuples equal the CSV. The inactive fixture is really inactive. SCK9650 and COL9983 really are absent. X2/X3 expectations match the bodies. | products rows; bodies of 01, 03, 41, 46 | `grep -E "^SCK1024-(XS\|S\|M\|L\|XL)-BLK," data/internship/erp/products.csv` (5 rows, all `true`) · `grep -E "^SCK1350-L-" data/internship/erp/products.csv` (8 rows, `RED` `false`) · `grep "^SCK1024-XS-BEI," data/internship/erp/products.csv` (`false`) · `grep -cE "^(SCK9650\|COL9983)" data/internship/erp/products.csv` → `0` · `python -c "from pathlib import Path; from order_triage.msg_reader import read_msg; print(read_msg(Path('data/internship/emails/03_Bestellung - CLT62581.msg')).body)"` |
| S5 | Non-orders have `customer: null`, so no lookup ran. The monkeypatch in T14 replaces exactly one stage. T16 asserts invariants, not answers. | emails 05, 42 | CLI on 05 and 42; the junk-file command from S5 |
| S6 | Each mutation fails the expected tests by name. If a mutation survives, add a test. The tree is clean afterwards. | §8.4 | `python -m pytest -q` · `git diff --stat` · `git checkout -- order_triage/` |
| S7 | Your own written expectation for three unseen emails versus the output. Translate ground-truth vocabulary: `technical_error` → `blocked`/`no_account_id`; ground truth `resolved` + inactive → `follow_up`. | 10, 22, 35 + their ground-truth rows | `grep -E "^(10\|22\|35)_" data/internship/email_ground_truth.csv` |
| S8 | README commands work from a fresh shell. The data is unchanged. No personal data, credentials or chat transcripts in the README. | checksum file | `sha256sum -c ~/d-one-data.sha256` |

**Candidate review examples** for the README's agent-use record. These are only possibilities to watch for; record what actually happened.
- The agent's first phone normaliser using 9 digits or exact strings (E5 / REC000036 would catch it).
- Booleans parsed by truthiness (E2).
- A test asserting `startswith("SCK1024")` instead of the exact code.
- Quantities attached by nearest number (X3).

---

## 11. README outline (the submission README, written in S8)

1. **What this is:** two lines plus a link to PLAN.md.
2. **Setup:**
   - Python 3.12; `python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt`.
   - Dependencies: extract-msg 0.58.3 and pytest.
   - **Data:** the supplied folder stays at `data/internship/` unchanged; `--data-dir` points elsewhere.
3. **Run the prototype:**
   - `python -m order_triage "data/internship/emails/01_Commande - CLT24592.msg"` (pretty JSON).
   - `python -m order_triage data/internship/emails` (JSON Lines).
   - Exit codes.
4. **Run the tests:** `python -m pytest -q`. It runs offline with no credentials and no model calls, and writes only to `tmp_path`.
5. **Supplied emails and fixtures used:**
   - Emails: 01 (end-to-end anchor, checked against its ground-truth row), 03, 05, 06, 14, 42 in the pipeline tests; 01, 03, 06, 14, 41, 46 bodies in the extraction tests.
   - The synthetic ERP fixture (`SYN…`/`TST…`, fake) and why it exists: the real ERP has no duplicates and no single-variant families.
6. **Output contract:** a short version of §5, with one example.
7. **Design and main choices, and why:** rules over LLM; exact matching over fuzzy; the cascade and conflict rule; `null` vs `[]`; the error vs business-outcome split.
8. **Alternatives considered:** at least the LLM extraction and fuzzy matching rows from §7, and why they were not chosen.
9. **Assumptions:** A1–A7 from §2.5, plus decisions D3, D7 and D9 as you finally chose them.
10. **Mocked or simulated stages:**
    - Classification and extraction are **real rules, not mocks**, but deliberately limited (§12). Say plainly that passing tests do not show the rules understand arbitrary emails.
    - T14 monkeypatches one stage to simulate a technical failure.
    - Synthetic ERP fixtures for duplicates and single-variant cases.
    - *If cut 5 was used:* which emails use transcribed items.
11. **Limitations and where it may struggle:** from §12, plus what S7 found.
12. **Unfinished work:** `<<placeholder: fill in at the end>>`
13. **Time spent:** `<<placeholder: your total and rough split>>`
14. **Agent-use record:**
    - **Tool and model:** Claude Code (VS Code extension), Claude Opus 5.5 for planning; confirm the model used for implementation.
    - **Representative prompts (paraphrased):** the planning prompt ("inspect the data first, resolve the ambiguous cases, write PLAN.md, no code") and one step prompt from §9.
    - **What I did myself:** `<<placeholder>>`
    - **One review example**, including the test command, result and decision: `<<placeholder: what was proposed, how you checked it (command + output), what you accepted or changed and why>>`
    - Mutation-check results from S6.
    - Note: no full chat histories, credentials or personal data are included.
15. **Interview demo script:**
    1. CLI on 01, compared side by side with the ERP rows. During the presentation show only ID and flag columns, e.g. `grep "CLT24592" data/internship/erp/customers.csv | cut -d, -f1,2,12`. The README asks that no personal data be displayed, even though this data is synthetic.
    2. CLI on 06 and 05.
    3. `python -m pytest -q`.
    4. Show T1 and P4, and explain why they fail on a wrong customer or variant.
    5. Show one mutation from S6.

---

## 12. Risks and limitations

| Risk / limitation | Effect | Mitigation now | Improve next |
|---|---|---|---|
| **Rule-based extraction misses unseen phrasing:** unusual separators, quantities in another sentence, partial or translated names, typos, number words above 12 | Mostly safe failures (`follow_up`). The one unsafe failure is an item silently dropped while another item resolves, giving a false `ready`. | The unrecognised-segment rule (D10); `ready` requires every line resolved; T16 invariants over all 50 emails; S7 manual check | LLM-assisted extraction proposing items that the same ERP matcher and `decide()` must verify; human review queue for low-evidence lines |
| **Phone path untested on real mail:** no supplied email contains a phone | The 8-digit suffix rule is checked only against synthetic text; in a larger ERP two customers could share a suffix (none do here) | E5/K8 cover the format variants; a suffix that is not unique falls through to the next identifier (D2) | Use `phonenumbers` (E.164) with the customer's country |
| **Keyword classification:** FR/DE/IT/EN only; mixed or oddly phrased mail | Misclassification. The D9 table makes the errors safe-side (cap at `follow_up`, or `not_order`). | C2–C6, T6, T7, T15 | Per-language keyword review with business users; optional LLM classifier with keyword fallback |
| **Policy choices** (D3 conflict → `blocked`, D8 duplicates, A1 pairs = units, packs not multiplied) | May not match how the sales team works | Documented as assumptions; each has one test, so a change is visible | Confirm with the business owner |
| **Ground-truth vocabulary differs from the README flow:** `technical_error` = blank ID; customers verified for non-orders; inactive codes `resolved` | Naive comparison would show false mismatches | Translation rules in §10 (S7); T2 compares only customer, code and quantity | — |
| **Time:** extraction rules and about 70 tests in about 5 h | Overrun | Test-first steps, email 01 working by about 2 h, an ordered cut list, and the mocked-extraction fallback | — |
| **Not handled:** quoted replies or forwards, HTML-only bodies, attachments, more than one customer per email, delivery addresses | None in this dataset (§2.2) | — | Strip quotes; fall back to the HTML body; parse the delivery address |

---

## 13. Requirements checklist

| README requirement | Where in this plan |
|---|---|
| Use a coding assistant for at least one substantive task | §9 S1–S5 (agent implements); §11 item 14 |
| Give it a clear task, expected behaviour and constraints | This plan; §9 step prompts |
| Review its output; accept, change or reject | §9 test-first rule; §10 checkpoints; per-step `git diff` |
| Independently check behaviour against the data and run the tests yourself | §10 grep/CLI commands; S6 mutations; S7 manual check |
| Record one concrete review example | §10 candidates; §11 item 14 placeholder |
| Only synthetic data; no credentials, personal info or full chat histories | §4.4 (output omits sender and phone); §11 items 14 and 15 |
| No model calls needed to run the prototype or tests | §1; §4.4; §8.1 |
| IDs and phones as strings; explicit booleans | §4.2 `erp.py`; E2, E3, E4 |
| Ground truth not an input; filenames not used | §4.4; G1, T12; T2 is test-only |
| Workflow: classify → not_order | §4.3; §6.3; C2, C3, T6, T7 |
| Workflow: customer ID → phone → email, unique, active, with account ID, otherwise blocked | §6.2; K2–K11; T4, T5 |
| Workflow: extract products and quantities; match exact variants | §6.4–6.6; X*, P* |
| Workflow: at least one product, all active and unambiguous, with quantities → ready, otherwise follow_up | §5.2; DE1–DE6; T1, T3, T9, T10 |
| Workflow: error for parsing and technical failures | §3 D12; §4.4; M2, E3, T13, T14 |
| Command that processes a supplied email and prints a structured result | §4.2 `__main__`; S2; T17 |
| Parse the `.msg` or document a fixture; close each message | §4.2 `msg_reader` (`try/finally`); M1 |
| If mocked, document it; real lookup and decision must run | Not mocked (§11 item 10); fallback documented (§9 cut 5, §7) |
| R1 non-order not treated as an order | §6.3; C2–C6; T6, T7, T15 |
| R2 lookup order; next identifier if not unique; never inactive or blank-ID | §6.2; D1, D2, D13; K4–K6, K11 |
| R3 code or description; active; exact size and colour; unresolved if several fit | §6.6; P1–P12 |
| R4 quantity kept with its product; omitted → null | §6.5; X1–X8; T3, T10 |
| R5 the five decisions | §5; DE1–DE8; T1–T14 |
| Output: category, account ID and verification, lines (code, quantity, match status), decision and reason; failures explicit | §5.1; §5.3 examples |
| README example: `SCK1024-M-BLK` ×2 → ready; no size → follow_up | T8, T9, P5 |
| One local test command; no Azure, paid service or model | §8.1 `python -m pytest -q` |
| Supplied ERP or small documented synthetic fixtures | §8.1 |
| Test areas 1–5 | 1: T1, T8, K2, P1, P4 · 2: K3, K4, K6, T4 · 3: P2, P5, P8, T9, T10 · 4: X2, X3, T1, T3, T10 · 5: C2, C3, T6, T7 |
| A test using a supplied email, checked against the ground truth | T1 + T2 (§8.2) |
| Explicit expected IDs, quantities and decisions; a check that fails on a wrong customer or variant | §8.1 conventions; §8.3 closing notes |
| Inspect assistant-written tests' expected values | §10 S1–S4 |
| No red-teaming engine, scoring, accuracy report, UI or service | §1; S7 is a manual three-email check; T16 asserts invariants only |
| Submission: code, tests, dependencies, fixtures; data location | §4.1; §11 items 2 and 5 |
| README contents (setup, commands, email used, assumptions, mocked stages, limitations, unfinished, time, design and alternative, struggles and improvements) | §11 items 2–13 |
| Agent-use record | §11 item 14 |
| Interview: walkthrough, run tests, explain assertions, setup and limitations, agent workflow | §11 item 15; S8 rehearsal |
| Do not modify data, write to ERP or cloud, create orders, send email, deploy; don't display personal data | §4.4; §10 S0/S8 checksum |
| 4–6 hours; stop and explain unfinished work | §9 timings, cut list; §11 item 12 |
