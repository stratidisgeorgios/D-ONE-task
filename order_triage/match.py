"""Match one requested item to exactly one catalogue variant, or say why not (PLAN.md §6.6).

- Full code (FAMILY-SIZE-COLOUR): exact lookup. Unknown -> "not_found" (never
  replaced by a variant guessed from the description). Known, but the text
  states another product, size or colour -> "conflict".
- Otherwise a family from a partial code ("SCK1024", "SCK1024-M") or a
  catalogue name: candidates are *all* variants (active and inactive) that fit
  the stated size and colour. One -> that variant; several -> "ambiguous".
- A found variant that is inactive -> "inactive" (identified, but not accepted).
- No code and no catalogue name -> "not_found".
There is no fuzzy matching and no "closest" variant.
"""

from .erp import Erp
from .models import Line, Product, RequestedItem


def match_item(item: RequestedItem, erp: Erp) -> Line:
    if item.code:
        parts = item.code.split("-")
        if len(parts) == 3:
            return _match_full_code(item, erp)
        return _match_partial_code(item, parts, erp)
    if item.name:
        return _match_family(item, erp.families_for_name(item.name), item.size, item.colour, erp)
    what = "only a generic product word" if item.generic else "no product code or catalogue name"
    return Line(item, "not_found", note=f"The text names {what}; no catalogue product can be identified.")


def _match_full_code(item: RequestedItem, erp: Erp) -> Line:
    product = erp.products.get(item.code)
    if product is None:
        hint = ""
        if item.name:
            hint = f" The text also names {item.name!r} ({', '.join(erp.families_for_name(item.name))}); confirm with the customer."
        return Line(item, "not_found", note=f"Code {item.code} is not in the catalogue.{hint}")

    problems = []
    if item.name and product.family not in erp.families_for_name(item.name):
        problems.append(f"the text names {item.name!r}, not {product.name!r}")
    if item.size_conflict or item.size_raw or (item.size and item.size != product.size):
        problems.append(f"the text states another size than {product.size}")
    if item.colour_conflict or (item.colour and item.colour != product.colour):
        problems.append(f"the text states another colour than {product.colour}")
    if problems:
        return Line(item, "conflict", note=f"Code {item.code} exists, but " + " and ".join(problems) + ".")
    return _found(item, product, "code")


def _match_partial_code(item: RequestedItem, parts: list[str], erp: Erp) -> Line:
    family, extra = parts[0], (parts[1] if len(parts) == 2 else None)
    if family not in erp.families:
        return Line(item, "not_found", note=f"Product family {family} is not in the catalogue.")
    if item.name and family not in erp.families_for_name(item.name):
        return Line(item, "conflict", note=f"Code {item.code} is not the product {item.name!r} named in the text.")

    size, colour = item.size, item.colour
    if extra in erp.sizes:
        if size and size != extra:
            return Line(item, "conflict", note=f"Code {item.code} says size {extra}, the text says {size}.")
        size = extra
    elif extra in erp.colour_codes:
        code_colour = erp.colour_codes[extra]
        if colour and colour != code_colour:
            return Line(item, "conflict", note=f"Code {item.code} says {code_colour}, the text says {colour}.")
        colour = code_colour
    elif extra is not None:
        return Line(item, "not_found", note=f"Code {item.code} is not a catalogue code.")
    return _match_family(item, (family,), size, colour, erp)


def _match_family(item: RequestedItem, families, size, colour, erp: Erp) -> Line:
    if not families:
        return Line(item, "not_found", note="No catalogue product with this name.")
    if item.size_raw:
        return Line(item, "not_found", note=f"Size {item.size_raw} does not exist in the catalogue.")
    if item.size_conflict or item.colour_conflict:
        return Line(item, "conflict", note="The text states more than one size or colour for this item.")

    candidates = [p for family in families for p in erp.variants(family, size, colour)]
    if not candidates:
        return Line(item, "not_found", note="No catalogue variant has the stated size and colour.")
    if len(candidates) > 1:
        missing = [word for word, value in (("size", size), ("colour", colour)) if value is None]
        reason = f"missing {' and '.join(missing)}" if missing else "several products share this name"
        return Line(
            item,
            "ambiguous",
            candidates=tuple(p.code for p in candidates),
            note=f"{len(candidates)} variants fit ({reason}); not guessing.",
        )
    return _found(item, candidates[0], "description")


def _found(item: RequestedItem, product: Product, matched_by: str) -> Line:
    if product.is_active:
        return Line(item, "matched", product_code=product.code, matched_by=matched_by)
    return Line(
        item,
        "inactive",
        product_code=product.code,
        matched_by=matched_by,
        note=f"Variant {product.code} exists but is inactive.",
    )
