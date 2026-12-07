# Internship take-home: build and test an email-processing prototype

## Goal

Use a coding agent to help build a small, runnable prototype that reads a customer email and identifies the customer and requested products in the supplied ERP data. Include automated tests that demonstrate the main behaviour and catch incorrect matches.

The focus is **agentic engineering**: how you define a task, use an agent, review its work and verify the result. You remain responsible for the code and tests.

Spend **4–6 hours**, including agent setup, testing and documentation. Stop at the time limit and explain anything unfinished. A simple solution is enough; there is no accuracy target.

## Working with a coding agent

Use an AI coding assistant of your choice for at least one substantive task, such as implementing the prototype or its tests. The assistant may suggest code, edit files or run commands. You do not need multiple agents or autonomous execution.

1. Give the assistant a clear task, expected behaviour and constraints.
2. Review its output and decide what to accept, change or reject.
3. Independently check important behaviour against the data and run the tests. Do not rely solely on the assistant's explanation or its claim that tests pass.
4. Record one concrete example of your review: what was proposed, how you checked it, and why you accepted or changed it.

**If you cannot access a coding agent without paying**, do not purchase a service for this exercise. Work manually and describe a prompt you would use, the output you would expect and how you would verify it. Label this as a proposed workflow, not an actual interaction. We will not penalize lack of paid access; the interview can discuss your approach.

Use only the supplied synthetic data and follow your tool's data-sharing rules. Do not share credentials, personal information or full chat histories. No agent or model calls should be required to run the submitted prototype or tests.

## Provided data

This folder contains a frozen copy of synthetic data; it does not contain real customer data.

| Input | Meaning |
|---|---|
| [emails/](emails/) | 50 Outlook `.msg` emails: order requests, appointment requests and product-information requests |
| [erp/customers.csv](erp/customers.csv) | Customer records, with account ID, email, phone and active status |
| [erp/products.csv](erp/products.csv) | Product variants, with a unique code, name, size, colour and active status |
| [erp/orders.csv](erp/orders.csv), [erp/order_lines.csv](erp/order_lines.csv) | Existing orders and their lines; background only, not orders to create |
| [email_ground_truth.csv](email_ground_truth.csv) | Expected interpretation of each email, linked by its `file` column |

An email is an incoming request, not an existing ERP order. It may mention several products, omit quantities or come from a customer whose account cannot be used.

- A customer record's `record_id` identifies the CSV row; `customer_account_id` is the business account code. A record may have no account ID or be inactive.
- `product_code` identifies an exact variant. For example, `SCK1024-M-BLK` identifies product family `SCK1024`, size M, black. Several variants may share a product name.
- In the ground-truth CSV, `classification`, `customer_identification` and `articles` are JSON values stored inside CSV cells. An article's `product_code` and `quantity` describe the expected variant and quantity; `exists: false` means the article is not in the catalog.
- Read IDs and phone numbers as strings. Convert CSV boolean strings such as `"false"` explicitly rather than treating nonempty strings as true.

Use ground truth to check your tests, **not as an input to the prototype**. Do not use filenames to identify a customer or product: some filenames contain customer IDs that may not appear in the email.

## Prototype

Implement the following local workflow:

```mermaid
flowchart TD
    A["Email: subject, body and sender"] --> B["Classify request"]
    B --> C{"Order request?"}
    C -- No --> N["not_order"]
    C -- Yes --> D["Find customer: account ID, then phone, then email"]
    D --> E{"Unique, active customer with account ID?"}
    E -- No --> F["blocked"]
    E -- Yes --> G["Extract products and quantities"]
    G --> H["Match each product to an exact ERP variant"]
    H --> I{"At least one product; all active and unambiguous, with quantities?"}
    I -- No --> J["follow_up"]
    I -- Yes --> K["ready"]
    A -. Parsing failure .-> L["error"]
    B -. Technical failure .-> L
    D -. Technical failure .-> L
    G -. Technical failure .-> L
    H -. Technical failure .-> L

    N --> O["Return structured result"]
    F --> O
    J --> O
    K --> O
    L --> O
```

Provide a command that processes at least one supplied email and prints or saves a structured result. You may parse the `.msg` directly or provide a saved subject/body/sender fixture transcribed from it. Document which email the fixture represents.

**An LLM is not required inside the prototype.** No LLM endpoint or credentials are provided; technology and provider choice are yours. Simple rules or mocked classification and extraction are acceptable; for example, use pytest fixtures or `unittest.mock`. Real local ERP lookups and decision logic must still run. If extraction is mocked, document what is simulated: passing tests do not establish that the prototype can understand arbitrary emails. The submitted prototype and tests must run without model calls.

### Required behaviour

1. Classify an email as an order request or another type. A non-order must not be treated as an order.
2. For an order, look for a customer by quoted account ID, then phone, then sender email. Try the next identifier if there is no unique match. Do not verify an inactive customer or a record without an account ID.
3. Match each requested product against the catalog by code or description. A successful match must identify an active product with the exact size and colour. If several variants fit, leave the product unresolved instead of guessing.
4. Keep each product's quantity with that product. Preserve an omitted quantity as null; do not invent one.
5. Return a decision: `not_order`, `blocked` for an unverified customer, `follow_up` for missing or unresolved order details, `ready` when the customer and at least one requested product and all quantities are valid, or `error` for a technical failure. `ready` does not mean creating a real order.

Return a JSON object or equivalent structured result containing the category, customer account ID and verification status, requested lines with product code, quantity and match status, and the decision and its reason. Report parsing or lookup failures explicitly.

For example, a verified customer requesting two units of `SCK1024-M-BLK` should receive that exact product code and quantity `2`. A request for the same product without a size, where several variants fit, should result in `follow_up`.

### Optional Python libraries

You may use any language or libraries. In Python, `csv`, `json` and `re` are sufficient for a basic implementation. [extract-msg](https://pypi.org/project/extract-msg/) can read `.msg` files: `Message.subject` and `Message.body` give the content, and `msg.getStringStream("__substg1.0_0C1F")` retrieves the sender email for the supplied data. Close each message after reading it.

## Automated tests

Provide one command that runs your tests locally without Azure, a paid service or model calls. Pytest or an equivalent test framework is fine. Use the supplied ERP data or small, clearly documented synthetic fixtures.

Cover at least these cases:

1. **Successful order:** an active customer and an existing exact product variant with a stated quantity produce `ready` and the correct IDs and quantity.
2. **Customer safety:** an unknown customer and an inactive customer are not verified or marked `ready`.
3. **Product safety:** an unknown product and an ambiguous description do not produce an accepted product or `ready`.
4. **Quantities:** a missing quantity stays null and requires follow-up; two products retain their own quantities.
5. **Non-order:** an appointment or product-information request is not processed as an order.

Include at least one test using a supplied email or a documented fixture transcribed from one, with expected values checked against the supplied ground truth. If classification or extraction is mocked, the test should exercise the real lookup and decision logic after the mock.

Use explicit expected IDs, quantities and decisions in your tests. Include at least one check that would fail if the prototype returned the wrong customer or wrong product variant. If the assistant wrote the tests, independently inspect their expected values and assertions.

You do not need to build a red-teaming engine, scoring framework, accuracy report, UI or deployed service.

## Submission and interview

Submit your solution as a repository or archive using the instructions provided by your interview contact. Include:

1. Prototype source code, tests, dependency declarations and any input fixtures. Include the supplied data your solution needs, or explain where to place it.
2. A short README with setup, prototype and test commands; which supplied email or fixture you used; assumptions; mocked stages; limitations; unfinished work; and time spent. Briefly explain the main design choices, why you made them, and at least one alternative you considered and did not choose. Describe where the solution may struggle and what you would improve next.
3. A brief agent-use record in the README: tool and model if known; one or two representative prompts or paraphrases; what you did yourself; and one example of reviewing and checking the output, including the test command, result and your decision. If no agent was accessible, describe your proposed workflow instead.

Do not include credentials, personal information or full chat histories.

Prepare to present your solution in the interview:

1. Walk us through the design, explain your choices and an alternative you considered, and show the prototype processing an email, its structured result and how it looks up the customer and products.
2. Run the tests and explain how their assertions detect a wrong customer or product. Show which supplied email or fixture you used.
3. Explain your setup, assumptions, mocked stages, limitations, unfinished work and time spent.
4. Describe your agent-assisted workflow: tool and model if known; one or two representative prompts or paraphrases; what you did yourself; and one example of reviewing and checking the output, including the test command, result and your decision. If no agent was accessible, describe your proposed workflow instead.

Have the code, tests and any fixtures available on your machine, with the commands ready to run. No slides or separate written report are required.

Do not modify the supplied dataset, write to ERP or cloud storage, create orders, send emails or deploy resources. Do not display credentials or personal information during the presentation.

## How we assess it

| Area | Weight | What we look for |
|---|---:|---|
| Agentic engineering | 35% | Clear instructions, review of agent output and independent verification; a reasoned proposed workflow if no agent was accessible |
| Tests | 30% | Meaningful assertions, coverage of the required cases and detection of incorrect matches |
| Prototype | 20% | A runnable path and sensible handling of missing or ambiguous information |
| Clarity | 15% | Clear demonstration, reasoned design choices and alternatives, reproducible commands and an honest account of limitations |

We value sound reasoning and verification over the choice of tool or the amount of generated code.
