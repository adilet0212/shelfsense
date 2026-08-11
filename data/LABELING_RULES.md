# Ground-Truth Labeling Rules

The eval is only meaningful if the ground truth is labeled by a consistent, stated policy.
These are the rules every record in `labeled_dataset.json` was labeled under. They are also
given to the model in the system prompt, so the task is well-posed rather than guesswork.

## Fields

| Field | Type | Rule |
|---|---|---|
| `brand` | string \| null | Brand as commonly written (e.g. `Lay's`, `Coca-Cola`). `null` if the title names no brand. |
| `product_name` | string | Core product noun **as stated**, Title Cased, with brand / size / pack / variant / organic markers removed. Common abbreviations are expanded (`TP`→`Toothpaste`, `PB`→`Peanut Butter`, `OJ`→`Orange Juice`, `Deo`→`Deodorant`). |
| `category` | enum | One of the closed taxonomy below. Never free text. |
| `size_value` | number \| null | Numeric magnitude of the net content. `null` if not stated or not expressible in the unit enum. |
| `size_unit` | enum \| null | One of `g`, `kg`, `ml`, `l`, `oz`, `fl_oz`, `lb`, `ct`. **If the stated unit is outside this set (e.g. "pint"), both `size_value` and `size_unit` are `null`** — the model is told this explicitly, so it is an instruction-following test, not a trick. |
| `pack_count` | integer \| null | Number of discrete units in a multipack (`3pk`→3, `6X330ML`→6, `dozen`→12). `null` for a single item. |
| `variant` | string \| null | Flavour, scent, or variant descriptor as stated, Title Cased. `null` if none. |
| `is_organic` | boolean | `true` only if explicitly indicated (`ORG`, `ORGANIC`, `Organics`). Absence of the word means `false` — never inferred from the product type. |

## Category taxonomy (closed set)

`produce` · `dairy` · `bakery` · `beverages` · `snacks` · `pantry` · `frozen` ·
`household` · `personal_care` · `meat_seafood`

## Deliberate design notes

- **Nullable fields are the point.** Roughly a third of records are missing size, pack count,
  or variant. A model that hallucinates a plausible value instead of abstaining is *wrong*, and
  the field-level metric catches that. Aggregate "did it return valid JSON" would not.
- **`product_name` is graded on strict normalized exact match** (lowercase, whitespace-collapsed).
  This is harsh for a free-text field and its score should be read as a floor, not a ceiling.
  It is reported separately rather than averaged away for exactly that reason.
- **`is_organic` tests negation.** Several records are organic-adjacent (`PC Organics`) and
  several are health-coded but not organic (`Free Run Eggs`) to catch type-inference bias.
- **Unit normalization is the most common real-world failure**, so units appear as `2LB`,
  `500G`, `1.89L`, `355ML`, `5.3oz`, `284 ML`, `2.63 L` — varying case and spacing.
