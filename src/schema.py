"""Pydantic schema for extracted retail product attributes.

This is handed to Continuum's `BaseAgent(output_schema=...)`, which validates the
model's output against it before returning. Anything that fails validation is
surfaced as a schema-validity failure rather than being silently coerced.
"""

from typing import Literal

from pydantic import BaseModel, Field

# Closed taxonomy. Keeping this a Literal (not a free string) is deliberate: it
# makes `category` an evaluable field instead of an unbounded text output, and it
# is what a real catalog pipeline would need downstream.
Category = Literal[
    "produce",
    "dairy",
    "bakery",
    "beverages",
    "snacks",
    "pantry",
    "frozen",
    "household",
    "personal_care",
    "meat_seafood",
]

# Canonical units. Anything outside this set must be reported as null rather than
# converted -- see LABELING_RULES.md.
SizeUnit = Literal["g", "kg", "ml", "l", "oz", "fl_oz", "lb", "ct"]


class ProductAttributes(BaseModel):
    """Structured attributes extracted from one messy product title."""

    brand: str | None = Field(
        default=None,
        description="Brand as commonly written, e.g. 'Lay's'. Null if the title names no brand.",
    )
    product_name: str = Field(
        description=(
            "Core product noun as stated, Title Cased, with brand, size, pack count, "
            "variant and organic markers removed. Expand common abbreviations "
            "(TP->Toothpaste, PB->Peanut Butter, OJ->Orange Juice, Deo->Deodorant)."
        )
    )
    category: Category = Field(description="Exactly one value from the closed taxonomy.")
    size_value: float | None = Field(
        default=None,
        description="Numeric net-content magnitude. Null if not stated.",
    )
    size_unit: SizeUnit | None = Field(
        default=None,
        description=(
            "Canonical unit. If the stated unit is outside the allowed set "
            "(e.g. 'pint'), set BOTH size_value and size_unit to null. Do not convert."
        ),
    )
    pack_count: int | None = Field(
        default=None,
        description="Units in a multipack (3pk->3, 6X330ML->6, dozen->12). Null for a single item.",
    )
    variant: str | None = Field(
        default=None,
        description="Flavour, scent or variant descriptor as stated, Title Cased. Null if none.",
    )
    is_organic: bool = Field(
        description=(
            "True only if explicitly indicated (ORG, ORGANIC, Organics). "
            "Never infer from product type."
        )
    )


# The eight fields, in report order. Single source of truth for the eval so the
# metric can never silently drift from the schema.
FIELDS: list[str] = list(ProductAttributes.model_fields.keys())
