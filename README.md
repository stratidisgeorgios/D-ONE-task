# Email order triage prototype

A small, local Python prototype that reads a customer email (Outlook `.msg`), decides whether it is an order, identifies the customer in the supplied ERP data, matches every requested product to one exact catalogue variant with its own quantity, and returns one of five decisions: `ready`, `follow_up`, `blocked`, `not_order` or `error`.

It uses deterministic rules only: no LLM, no network, no credentials. Wherever the email is unclear, the result says so (`follow_up` or `blocked`) instead of guessing. The full design rationale, data findings and test plan are in [PLAN.md](PLAN.md).

---

## Quick start

Requires Python 3.10+ (developed on 3.12.3).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt          # extract-msg 0.58.3, pytest 9.2.0

# One email: pretty JSON
python -m order_triage "data/internship/emails/01_Commande - CLT24592.msg"

# A folder: one JSON object per line
python -m order_triage data/internship/emails

# Tests (offline; nothing is written except pytest's temporary folder)
python -m pytest -q                       # 119 passed
```

- **Data location:** the supplied data stays where it was delivered, under `data/internship/`. It is read-only and is never modified. To use a copy elsewhere, pass `--data-dir PATH`; that folder must contain `erp/customers.csv` and `erp/products.csv`.
- **CLI exit codes:**
  - `0`: every file was processed (whatever the decisions).
  - `1`: at least one result is `error`.
  - `2`: the ERP files could not be loaded.

---

## How it works

### The pipeline

```
 .msg file
    │  msg_reader.read_msg        subject, body, sender address (the filename is NOT passed on)
    ▼
 classify.classify                order_request / appointment_request / product_information_request / other
    │   not an order ──────────►  not_order        (customer and products are not looked up)
    ▼
 customer.identify_customer       account ID → phone → sender email over customers.csv
    │   not verified ──────────►  blocked          (products are not extracted)
    ▼
 extract.extract_items            each requested product with its own size, colour, quantity
    ▼
 match.match_item  (per item)     exactly one catalogue variant, or a reason why not
    ▼
 decide.decide                    ready / follow_up
                                  (any exception in any stage → error, naming the stage)
```

Each stage is one small module and is tested on its own; `pipeline.py` only wires them together, following the assignment's flowchart.

### 1. Reading the email (`msg_reader.py`)

- **What is read:** `extract-msg` opens the file and the reader takes the subject, the plain-text body and the sender **address**. The address comes from the MAPI stream `__substg1.0_0C1F`, because `msg.sender` only returns the display name. Every message is closed in a `finally` block.
- **Normalisation:** line endings and Unicode composition are unified.
- **Failures:** a missing file, a file that isn't a `.msg`, or one with neither subject nor body raises `MsgParseError`, which the pipeline reports as `error` in stage `parse`.
- **No filename:** the `Email` object has only `subject`, `body` and `sender`. The filename never reaches the logic; it is added to the result as `source` for display only.

### 2. Classification (`classify.py`)

Keyword rules on the subject and body in French, German, Italian and English. All matching runs on *folded* text (lowercase, accents removed). Folding never changes the text length, so every match points back to the original wording.

| Signal | Examples of the words matched |
|---|---|
| Order | commande/commander, bestellen/Bestellung, ordine/ordinare, order, purchase |
| Appointment | rendez-vous, Termin/Terminanfrage (but not *Liefertermin*), appuntamento, meeting, appointment |
| Information | informations/renseignements, Informationen/Auskunft, informazioni, information |

| Order word | Appointment/info word | Names a product (code or catalogue name) | Category |
|---|---|---|---|
| yes | no | – | `order_request` |
| no | yes | – | the non-order category |
| yes | yes | yes | `order_request`, with `other_requests` set → never `ready` |
| yes | yes | no | the non-order category ("a meeting to discuss a future order") |
| no | no | yes | `order_request` (a bare product list) |
| no | no | no | `other` |

### 3. Customer identification (`customer.py`, lookups in `erp.py`)

1. **Collect identifiers:** account IDs quoted anywhere (`CLT` + 5 digits, also `clt-24592`), phone-like tokens in the body, and the sender address.
2. **Look up, in order** account ID → phone → email. For each identifier present, collect *every* matching record, active or not. This becomes the `lookup` trail in the output.
3. **Choose a record:** the chosen record is the first identifier that matched **exactly one** record. If none did, the status is `ambiguous` (some identifier matched several records) or `not_found`.
4. **Check the chosen record:** it must be active (otherwise `inactive`) and have an account ID (otherwise `no_account_id`).
5. **Check for disagreement:** if another identifier matches exactly one *different* record, the status is `conflict`.
6. **Result:** otherwise the status is `verified`. Only `verified` continues; every other status means `blocked`.

How the comparisons work:
- **Email addresses** are compared case-insensitively.
- **Phones** are compared on their **last 8 digits** after dropping a `(0)` trunk marker. This makes `+43 732 36783 777` equal to `0732 36783777`.
  - The key is 8 digits, not 9, because one customer's number has only 9 digits including its trunk 0.
  - A leading `00` is never treated as an international prefix: five national numbers in the data start with `00`.

### 4. Product extraction (`extract.py`)

This is the rule-heavy part. Its one job is to keep every quantity with its own product.

1. **Clean (`order_text`):** blank out the signature (from a line starting "Best regards", "Mit freundlichen Grüßen", "Cordialement", "Cordiali saluti"…), a leading greeting, and delivery clauses ("Merci de livrer à …", "Lieferung an …", "delivered to …") up to the end of their sentence. Street numbers, postcodes and signature lines therefore can't become quantities. Blanking keeps every position valid.
2. **Segments:** split at sentence ends, `;`, line breaks and the words *and, as well as, und, sowie, et, ainsi que, e, ed, nonché*.
3. **Pieces and anchors:** split each segment at commas into pieces, and look in each piece for an anchor. In priority order:
   - a product code with a catalogue prefix (`SCK1024-M-BLK`, or partial `SCK1024` / `SCK1024-M`);
   - a full catalogue product name. Matching ignores case and accents, and treats space, hyphen and slash alike.
   - a generic product word (`socks`, `chaussette`, `calze`, `…socken`, `…strümpfe`).

   A code and a name in the same piece describe one item; the name is kept for a consistency check.
4. **Build items:**
   - A piece with an anchor starts an item.
   - A piece without one (", taille S", ", rouges", ", en 8 exemplaires") belongs to the item before it, or to the first item if it comes first.
   - A segment with no anchor but with a size, colour or quantity becomes an **unrecognised item**, so an unknown product is reported rather than dropped.
5. **Read attributes:** inside each item, first blank the code, product name, account IDs and phone numbers (so `Kompressionsstrümpfe Schwarz M`, `3er-Pack`, `20 DEN` or `1024` cannot be misread). Then read:
   - **Size**, only after a size word: *taille, Größe, size, taglia, misura*. XS/S/M/L/XL are catalogue sizes. Anything else ("XXL", "39") is kept and leads to `not_found`. Two sizes (`M/L`) are a conflict.
   - **Colour**, from inflected words in the four languages (rouges, rot, blaue, grigio, bleu marine…). Two different colours are a conflict.
   - **Quantity**, from these forms:
     - digits or a number word (1–12) before a unit: *paires, paia, Paar, pairs, Stück, pièces, exemplaires…*;
     - a dozen word (*ein Dutzend* = 12, *2 dozen* = 24);
     - `3x` / `x 3`;
     - `quantité: 6`.

     Otherwise a bare 1–3 digit number directly before the product in the same piece ("7 blaue …") counts. No value → `missing` (null). Zero or negative → `invalid`. Two different values → `conflicting`.

### 5. Catalogue matching (`match.py`)

- **Full code:** exact lookup.
  - An unknown code is `not_found`. It is never replaced by a variant guessed from the description; the note names the described product as a hint for a person.
  - A known code whose text states another product, size or colour is `conflict`.
- **Catalogue name or partial code:** the candidates are **all** variants of that family (active *and* inactive) that fit the stated size and colour.
  - Exactly one → that variant.
  - Several → `ambiguous`, with the candidate list.
  - None → `not_found`.
- **Inactive variant:** a found variant that is inactive is `inactive`. It is identified but not accepted.
- **Neither:** no code and no catalogue name → `not_found`.
- **No fuzzy or "closest" matching** anywhere.

### 6. The decision (`decide.py`, a pure function)

| Decision | When |
|---|---|
| `not_order` | the category is not `order_request` |
| `blocked` | the customer status is anything but `verified` |
| `follow_up` | see the list below |
| `ready` | a verified customer, at least one line, every line `matched` with a `stated` quantity, no product repeated, no extra request |
| `error` | a technical failure in any stage (unreadable file, malformed ERP data, an unexpected exception), reported with the stage, the exception type and its message |

`follow_up` is returned for any of these:
- no products were recognised;
- a line is not `matched`;
- a quantity is not `stated`;
- the same product is requested twice;
- the email also contains an appointment or information request.

### Walkthrough: `01_Commande - CLT24592.msg`

The address in the body is elided here.

> **Subject:** Commande - CLT24592
> **Body:** Bonjour, je souhaite commander 4 paires de Kniestrümpfe Elegance (COL1200-XL-BEI) ainsi que des chaussettes Herrenstrümpfe Business Classic, taille S, rouges, en 8 exemplaires. Merci de livrer à […], AT. Mon numéro client est CLT24592.

1. **Classify:** "commander" is an order word and there are no appointment or info words, so the category is `order_request`.
2. **Customer:**
   - Quoted ID `CLT24592` → `[REC000026]`.
   - No phone in the body.
   - The sender address → `[REC000026]`.
   - Chosen: REC000026 via the account ID. It is active, has an account ID, and no identifier points elsewhere → `verified`.
3. **Extract:** the greeting and the delivery clause are blanked, and the text splits at "ainsi que":
   - "je souhaite commander **4 paires** de Kniestrümpfe Elegance (**COL1200-XL-BEI**)": code plus matching name, quantity 4.
   - "des chaussettes **Herrenstrümpfe Business Classic**, taille **S**, **rouges**, en **8** exemplaires": name, size S, colour Red, quantity 8.
   - "Mon numéro client est CLT24592" has no product and no attributes, so it is ignored. The ID is blanked and can't become a quantity.
4. **Match:**
   - `COL1200-XL-BEI` exists, is active, and its name agrees → `matched` by code.
   - Herrenstrümpfe Business Classic + S + Red → exactly one variant, `SCK1024-S-RED`, active → `matched` by description.
5. **Decide:** verified, 2 of 2 lines matched with quantities → **`ready`**.

<details>
<summary>Full output (abridged formatting)</summary>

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
</details>

### What it does with the ten emails read closely during planning

| Email | Decision | Why |
|---|---|---|
| 01 | `ready` | CLT24592; COL1200-XL-BEI ×4 (code), SCK1024-S-RED ×8 (description) |
| 28 | `ready` | CLT94259, quoted only in the signature; SCK1350-L-GRY ×1 from "Laufsocken Marathon Pro, size L, grey" |
| 03 | `follow_up` | COL1200-XL-BEI has no quantity (null); SCK9087-L-RED ×3 keeps its own 3 |
| 41 | `follow_up` | 10 and 5 Stück, "ein Dutzend" = 12; `SCK9650-XL-BLU` is not in the catalogue and is **not** replaced by CHS6300 |
| 46 | `follow_up` | CHS6100-S-GRN ×10; "Bamboo Ankle Warmers" is not in the catalogue; "1 Patel Junction" in the signature is ignored |
| 06 | `blocked` | REC000028 / CLT26361 is inactive |
| 14 | `blocked` | sender REC000075 has no account ID |
| 21 | `blocked` | sender REC000111 has no account ID |
| 05 | `not_order` | appointment request |
| 42 | `not_order` | information request, even though it quotes a valid code |

A run over all 50 supplied emails (`python -m order_triage data/internship/emails`) finishes with no `error`: 11 `ready`, 25 `follow_up`, 6 `blocked`, 8 `not_order`. The 40 emails not read during planning were kept as a held-out set and have not been checked one by one (see *Unfinished work*).

---

## Output contract

One JSON object per email. Full field table and invariants: [PLAN.md §5](PLAN.md#5-output-contract).

| Field | Meaning |
|---|---|
| `source` | file name, for display only |
| `category`, `other_requests` | classification |
| `customer` | `null` if no lookup ran; otherwise `status` (`verified`, `inactive`, `no_account_id`, `not_found`, `ambiguous`, `conflict`), `verified`, `account_id`, `record_id`, `matched_by`, `quoted_account_ids`, `lookup` (record IDs per identifier) |
| `lines` | `null` if extraction did not run (`not_order`, `blocked`, `error`); `[]` if it ran and found nothing |
| `lines[]` | `requested_text`, `requested_code`, `product_code` (set only for `matched` and `inactive`), `match_status`, `matched_by`, `candidates`, `quantity` (set only when `quantity_status` is `stated`), `quantity_status`, `note` |
| `decision`, `reason` | the decision and a human-readable explanation |
| `error` | `{stage, type, message}` for `error`, otherwise `null` |

The output does not repeat the sender address or phone numbers; the lookup trail lists record IDs only.

---

## Project layout

```
order_triage/
  models.py      data classes and the allowed status values
  text.py        fold() and the account-ID / phone patterns shared by two stages
  msg_reader.py  .msg → Email
  erp.py         CSV loading (explicit booleans, strings everywhere else) and lookups
  classify.py    keyword classification
  customer.py    identifier finding and the ID → phone → email cascade
  extract.py     product mentions, sizes, colours, quantities
  match.py       exact-variant matching
  decide.py      decision rules (pure)
  pipeline.py    stage order, error capture, JSON shape
  __main__.py    command line
tests/
  helpers.py     paths, email builders, the synthetic ERP fixture, ground-truth reader (tests only)
  conftest.py    fixtures: real ERP, synthetic ERP
  test_*.py      one file per module, plus end-to-end tests in test_pipeline.py
```

---

## Tests

`python -m pytest -q` runs **88 test functions (119 cases after parametrisation)** in about 1–2 seconds, offline.

| File | Cases | Covers |
|---|---:|---|
| `test_erp.py` | 9 | every record loaded (multi-line addresses), explicit booleans, invalid booleans rejected, IDs and phones kept as strings, phone key, lookups |
| `test_msg_reader.py` | 2 | subject, body and sender **address** from email 01; corrupt and missing files |
| `test_classify.py` | 13 | orders, appointment (05), information request with a valid code (42), mixed requests, "future order" meeting, subject keywords per language, *Liefertermin* |
| `test_customer.py` | 13 | the cascade, every status, inactive ID not falling through, conflicts, phone lookup, duplicate identifiers (synthetic ERP) |
| `test_extract.py` | 26 | quantities before and after products, missing quantity not borrowed, "ein Dutzend", signature and address numbers ignored, name words and digits not misread, zero, negative and conflicting quantities, unrecognised items kept, "ein paar", dates |
| `test_match.py` | 14 | exact code, unknown code, inactive variant, exact variant from a description, ambiguity (inactive variants count), code/text conflicts, unknown code not replaced, partial codes, single-variant family (synthetic) |
| `test_decide.py` | 19 | each decision rule on plain objects |
| `test_pipeline.py` | 23 | end to end on supplied emails 01, 03, 05, 06, 14, 21, 28, 41, 42, 46; the README examples; the filename trap; corrupt file; failing stage; contract invariants on all 50 emails; CLI |

The required test areas:

| Required area | Tests (selection) |
|---|---|
| 1 · Successful order | `test_email_01_ready`, `test_readme_example_two_units_ready`, `test_verified_by_account_id`, `test_description_resolves_exact_variant` |
| 2 · Customer safety | `test_unknown_customer_not_verified`, `test_inactive_customer_not_verified`, `test_email_06_inactive_customer_blocked`, `test_inactive_id_does_not_fall_through_to_active_sender`, `test_email_14_customer_without_account_id_blocked`, `test_conflicting_identifiers_block`, `test_duplicate_identifier_is_not_unique` |
| 3 · Product safety | `test_unknown_code_not_found`, `test_missing_size_is_ambiguous`, `test_readme_example_without_size_follow_up`, `test_unknown_code_not_replaced_by_name`, `test_unknown_and_known_products_keep_their_quantities`, `test_inactive_product_not_ready` |
| 4 · Quantities | `test_missing_quantity_not_borrowed`, `test_email_03_missing_quantity_follow_up`, `test_quantity_before_and_after`, `test_codes_with_quantity_before` |
| 5 · Non-order | `test_appointment_is_not_order`, `test_info_request_with_valid_code_is_not_order`, `test_email_05_appointment_not_order`, `test_email_42_information_request_not_order` |
| Technical error | `test_corrupt_msg_is_error`, `test_stage_exception_is_error_not_ready`, `test_unreadable_file_raises_parse_error`, `test_invalid_boolean_rejected`, `test_cli_reports_unloadable_erp` |

### The supplied email checked against the ground truth

`test_email_01_ready` runs the real pipeline on `01_Commande - CLT24592.msg` and asserts literal values. `test_email_01_literals_match_ground_truth` then proves those same literals equal the ground-truth row. It is the only code that reads `email_ground_truth.csv`, and `test_package_never_reads_ground_truth` checks that the package never mentions that file.

| | Expected in the test | Ground-truth row | ERP row |
|---|---|---|---|
| Customer | `CLT24592` / `REC000026`, verified | `customer_account_id` CLT24592, `verification` verified | `customers.csv`: `REC000026,CLT24592,…,true` |
| Line 1 | `COL1200-XL-BEI`, 4, matched | `COL1200-XL-BEI`, quantity 4, resolved | `products.csv`: `COL1200-XL-BEI,Kniestrümpfe Elegance,…,XL,Beige,…,true` |
| Line 2 | `SCK1024-S-RED`, 8, matched | `SCK1024-S-RED`, quantity 8, resolved | `products.csv`: `SCK1024-S-RED,Herrenstrümpfe Business Classic,…,S,Red,…,true` |
| Decision | `ready` | (the ground truth has no decision column; derived from the rules) | |

### How the assertions catch a wrong customer or a wrong variant

- **Exact equality:** `test_email_01_ready` compares the `(account_id, record_id)` pair and the **whole** list of `(product_code, quantity, status)` with `==`. Each of these would fail it:
  - another customer;
  - another variant of the same product, e.g. `SCK1024-S-BLK` instead of `SCK1024-S-RED`;
  - swapped quantities;
  - a missing or extra line.
- **Exact variant codes:** `test_description_resolves_exact_variant` requires `SCK1024-S-RED`, not just the SCK1024 family. `test_misleading_name_resolves_stated_variant` requires `CHS2201-L-RED`, although the product's *name* contains "Schwarz M".
- **No substitution:** `test_unknown_code_not_replaced_by_name` requires `product_code is None`, not the guessable `CHS6300-XL-BLU`.
- **Never the active sender:** `test_inactive_id_does_not_fall_through_to_active_sender` requires `REC000028`, never the active sender's `REC000026`.

### Deliberate bugs (mutation check)

Each bug below was applied to a **copy** of the project and the suite was run against it. These are the agent's runs; they are listed so you can repeat them.

| Bug | Edit | Tests that failed |
|---|---|---|
| B1 · ignore the customer active flag | `customer.py`: delete `elif not chosen.is_active: status = "inactive"` | 3: `test_inactive_customer_not_verified`, `test_inactive_id_does_not_fall_through_to_active_sender`, `test_email_06_inactive_customer_blocked` |
| B2 · first matching variant wins | `match.py`: `if len(candidates) > 1:` → `if False:` | 5: `test_missing_size_is_ambiguous`, `test_missing_colour_counts_inactive_variants`, `test_family_code_only_is_ambiguous`, `test_single_variant_and_inactive_in_ambiguity`, `test_readme_example_without_size_follow_up` |
| B3 · swap quantities between items | `extract.py`: reverse the items' quantities before returning | 10, incl. `test_email_01_ready`, `test_quantity_before_and_after`, `test_missing_quantity_not_borrowed`, `test_unknown_and_known_products_keep_their_quantities` |
| B4 · truthy booleans | `erp.py`: `parse_bool(row["is_active"], where)` → `bool(row["is_active"])` | 8, incl. `test_active_flags_parsed_explicitly`, `test_inactive_variant_not_accepted`, `test_inactive_product_not_ready`, `test_email_06_inactive_customer_blocked` |
| B5 · fall through to an active record | `customer.py`: choose the first unique record that is *active* | 3: the three inactive-customer tests above |

To repeat one yourself:
1. Commit your work.
2. Make the edit.
3. Run `python -m pytest -q`.
4. Restore with `git checkout -- order_triage/`.

---

## Design choices and why

- **Deterministic rules, no model at runtime.** The assignment forbids model calls in the prototype and tests. Rules can be explained line by line and give the same answer every time. Their limits are listed honestly below.
- **Unresolved beats guessed.** No fuzzy matching, no default size or colour, no "closest" product, no summing of repeated lines. Every uncertain case has its own status and ends in `follow_up` or `blocked`, which a person can act on.
- **Small modules with one job each.** Parsing, classification, extraction, ERP lookup, matching and decision are separate, so each can be tested alone and explained in an interview. `decide()` is a pure function over plain objects.
- **`csv` instead of pandas.** Every value stays a string (phones keep leading zeros) and `is_active` must be exactly `true`/`false`. `bool("false")` would be `True`, and test E2 / bug B4 show the difference.
- **`null` versus `[]`.** `lines: null` means the extraction stage did not run; `[]` means it ran and found nothing. The output therefore shows how far the flowchart got.
- **`error` only for technical failures.** Unknown, inactive or unverifiable customers are business outcomes (`blocked`), not errors.
- **The filename is structurally unavailable.** It is not a field of `Email`. Test T12 renames a copy of email 01 to a misleading `CLT99999 - Ordine.msg` and gets the identical result.

### How the ambiguous cases are decided

Summary; the reasoning and requirement quotes are in [PLAN.md §3](PLAN.md#3-decisions-step-2).

| Case | Behaviour |
|---|---|
| Quoted ID → inactive record, sender → active record | `blocked` (`inactive`); never falls through to the sender |
| An identifier matches several records, only one active | not unique; try the next identifier, else `blocked` (`ambiguous`) |
| Identifiers point to different customers | `blocked` (`conflict`) ¹ |
| Valid code, but the text gives another size, colour or product | line `conflict` → `follow_up` |
| Family only, or size/colour missing | candidates include inactive variants; several → `ambiguous` |
| Unknown code next to a real product name | `not_found` with a hint; never substituted |
| Quantities | digits or number words 1–12 with a unit; dozens ×12; pairs = units; ≤0 `invalid`; two values `conflicting` ¹ |
| Same product twice | both lines kept → `follow_up` |
| Order mixed with an appointment or info request | `order_request` with `other_requests`, decision capped at `follow_up` ¹ |
| No recognisable product | `follow_up` with `lines: []`; attribute-only text becomes a `not_found` line |
| Unknown quoted ID, registered sender | verified by email (the README's "try the next identifier") |
| Ground truth's `technical_error` (registered record without account ID) | our `blocked` / `no_account_id`, not `error` |

¹ PLAN.md left these three for a decision and none was made, so the plan's recommended option is implemented. Each has a test, so changing the policy is visible.

## Alternatives considered

- **LLM extraction** (API or local model) behind the same interface. It handles free phrasing far better. It was rejected for this prototype: model calls are not allowed at runtime, output is non-deterministic and harder to verify, and it needs credentials or a heavy install. It is the natural next step, with the same ERP matching and `decide()` verifying whatever it proposes.
- **Fuzzy matching** (difflib/rapidfuzz) of descriptions. It would catch typos, but a similarity threshold picks a "closest" product, which is exactly the guessing the assignment forbids.
- **Mocked extraction** (hand-written items per email, with real lookup and decision). The assignment allows it and it is simpler, but it would not show the prototype reading a real email. It was kept as the fallback plan and was not needed.
- **Pure ID-first cascade without conflict detection.** About 5 lines simpler. Rejected because it can verify the quoted account while the sender is a *different* registered customer.

## Assumptions

1. A catalogue unit is one listed variant. "N pairs / paires / Stück / exemplaires" means quantity N, and pack products are not multiplied.
2. Sizes are read only from a code or after a size word; a lone "M" or "XL" in running text is not a size.
3. A phone in an email ends with the same 8 digits as the CSV number.
4. Requested items are in the body. The subject is used for classification and account IDs only.
5. The 0C1F sender address belongs to the customer, not to a shared mailbox.
6. A product described without a code uses its full catalogue name (case, accents and hyphens may differ).
7. The emails are short, single requests without quoted replies; this holds for all 50 supplied emails.

## Mocked or simulated stages

- **Nothing is mocked in the prototype.** Classification and extraction are real, deliberately limited rules, and every lookup uses the real CSVs. Passing tests do **not** show that the rules understand arbitrary emails; they show the behaviour on the supplied emails and the documented cases.
- **Synthetic test inputs:**
  - A **synthetic ERP fixture** (`tests/helpers.py`, all values fake: `SYN…`, `CLT0000x`, `TST…`, `@example.com`) tests two cases the real data lacks: duplicate identifiers and a single-variant family.
  - Short **synthetic email texts** (built with `make_email`) test specific phrasings. Each test states its input literally.
- **One simulated failure:** `test_stage_exception_is_error_not_ready` replaces the matching stage with one that raises, to exercise the technical-error path.

## Limitations and where it may struggle

- **Phrasing outside the rules:**
  - quantities in a different sentence from the product ("… Laufsocken Marathon Pro. Size L, black, 2 pairs.") become an unrecognised line;
  - a bare number *after* a product ("SCK1024-M-BLK 3") is not read;
  - number words above twelve are not read;
  - partial or translated product names ("Marathon running socks") are not matched;
  - typos are not handled.

  The result is a safe `follow_up`, but not the answer a person would give.
- **Silently dropped items:** the one unsafe failure would be an item written with no code, no catalogue name, no sock word and no size, colour or quantity (e.g. "the same as last time") next to a valid item, which could give `ready`. The unrecognised-item rule makes this rare but cannot exclude it.
- **Classification:** keywords in four languages only. An order written without any order word next to a meeting or information request is classified as the non-order: safe, but the order is not processed.
- **Phone lookup has never seen a real email phone:** none of the 50 emails contains one. The 8-digit rule is collision-free for these 150 customers but could collide in a larger ERP; a collision would show up as `ambiguous`, not as a wrong match.
- **Pairs and packs:** "6 pairs" of a 3-pack product is read as 6 units.
- **Not handled:** quoted replies or forwards, HTML-only bodies, attachments, several customers in one email, delivery-address extraction.

## What I would improve next

1. LLM-assisted extraction that only *proposes* items, while the existing ERP matcher and `decide()` still verify everything.
2. A human review queue that shows the `ambiguous` candidates and the hints for unknown codes.
3. Phone matching with the `phonenumbers` library (E.164) using the customer's country.
4. Stripping quoted replies, an HTML-body fallback, and parsing the delivery address.
5. Keyword lists reviewed by native speakers and the sales team.

## Deviations from PLAN.md

- **Folding:** `fold()` does not turn `-`, `_` and `/` into spaces. Instead, name and keyword patterns accept those separators explicitly. This keeps `-` and `/` visible to the quantity rules, so negative numbers and dates such as `12/10` are recognised.
- **Partial codes:** `RequestedItem` has no `family_code` field. Partial codes (`SCK1024`, `SCK1024-M`) stay in `code` and the matcher interprets them. `size_conflict` and `quantity_values` were added for clearer notes.
- **Test order:** the plan asked for tests to be written before the code in each step. In this session the code and tests were written in one pass, with the tests' literal values taken from the plan (fixed before any code existed). The mutation check above shows the tests can fail.
- **Extra tests:** more than the plan listed, e.g. number words, "ein paar", dates and unit prices as non-quantities, partial codes, the CLI's ERP-failure path, and per-language subject keywords.

## Unfinished work

- **S7 sanity check:** the manual check of three pre-registered held-out emails (`10_Order request - CLT21915.msg`, `22_Commande.msg`, `35_Bestellung.msg`; see PLAN.md §9 S7) is still to be done by a person. Write down the expected decision before running them.
- **Open decisions:** D3, D7 and D9 use the plan's recommended option and still need an explicit yes or no.
- `<<placeholder: anything else left unfinished at the time limit>>`

## Time spent

`<<placeholder: total time and rough split (setup, planning, implementation, review, documentation)>>`

---

## Agent-use record

- **Tool and model:** Claude Code (VS Code extension), model Claude Opus 5.5, used for both the plan and the implementation.
- **Representative prompts (paraphrased):**
  1. *"Write a thorough implementation plan for the assignment; planning only. Inspect the data first and report counts and examples. Resolve the listed ambiguous cases with a recommendation each. Give the design, output contract, matching rules, a test plan with literal expected values and deliberate bugs, a build order with review checkpoints, and a requirements checklist. Hard constraints: never modify the data; no ground truth or filenames at runtime; no model calls; IDs and phones as strings; explicit booleans; never guess a customer, variant or quantity."*
  2. *"Implement the plan, be thorough, and write a README on how it works."*
- **What the agent did:**
  - inspected the data with read-only scripts (results in PLAN.md §2);
  - wrote PLAN.md, the package, the tests and this README;
  - ran the test suite (119 passed) and the five mutation checks above;
  - ran the CLI over the closely-read emails and over all 50 (aggregate counts only);
  - confirmed with SHA-256 checksums that the 56 supplied data files are unchanged.
- **What I did myself:** `<<placeholder>>`
- **One review example:** `<<placeholder: what was proposed, how you checked it (command and output), and what you accepted or changed, and why>>`

  Possible sources for this example, listed as suggestions, not as things that happened:
  - rerun a mutation from the table above and look at which test fails;
  - check `test_email_01_ready`'s literals against `grep -n "CLT24592" data/internship/erp/customers.csv` and `grep -nE "^(COL1200-XL-BEI|SCK1024-S-RED)," data/internship/erp/products.csv`;
  - review the phone rule against REC000036 (`grep -n "^REC000036," data/internship/erp/customers.csv`).

  Full chat histories are not included.

## Interview demo script

```bash
source .venv/bin/activate
python -m order_triage "data/internship/emails/01_Commande - CLT24592.msg"     # ready
grep "CLT24592" data/internship/erp/customers.csv | cut -d, -f1,2,12          # ID columns only
grep -E "^(COL1200-XL-BEI|SCK1024-S-RED)," data/internship/erp/products.csv | cut -d, -f1,2,5,6,11
python -m order_triage "data/internship/emails/06_Order request - CLT26361.msg"   # blocked: inactive
python -m order_triage "data/internship/emails/03_Bestellung - CLT62581.msg"      # follow_up: missing quantity
python -m order_triage "data/internship/emails/05_Richiesta appuntamento.msg"     # not_order
python -m pytest -q                                                                # 119 passed
python -m pytest -q tests/test_pipeline.py -k "email_01"                           # the anchor tests
```

During the presentation, show only ID and flag columns of the ERP rows (as above). The data is synthetic, but the assignment asks that no personal information be displayed.

## Data and privacy

- **Data unchanged:** the supplied files under `data/internship/` are never written. To check, record a checksum list with `find data/internship -type f -print0 | sort -z | xargs -0 sha256sum > ~/d-one-data.sha256` before working, then compare later with `sha256sum -c ~/d-one-data.sha256`.
- **Nothing leaves the machine:** no network access, no model calls, no credentials.
- **Output:** the result never echoes sender addresses or phone numbers.
