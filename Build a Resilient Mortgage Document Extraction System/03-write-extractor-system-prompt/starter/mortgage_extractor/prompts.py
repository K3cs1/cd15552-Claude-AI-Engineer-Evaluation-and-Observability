"""System prompts, normalization rules, and few-shot examples.

The prompts in this module teach the extractor *how* to handle the cases the
schema alone cannot enforce: when to return null instead of fabricating, how to
normalize informal numerics, and how to record arithmetic discrepancies
verbatim rather than silently correcting them.

The single source of truth for normalization is :data:`NORMALIZATION_RULES`,
which is interpolated into every extractor system prompt and is the canonical
reference for the rules described in the module docstrings of
:mod:`mortgage_extractor.schema` and :mod:`mortgage_extractor.models`.
"""
from __future__ import annotations

from mortgage_extractor.models import DocumentType

NORMALIZATION_RULES = """\
Normalization rules (these change how a stated value is written, never whether it was stated):
- Square footage: a plain integer with no separators, units, or qualifiers. "about 2,400 sq ft" → 2400; "~1,850 SF" → 1850.
- Currency: a plain number in dollars with no symbol or separators. "$485,000" → 485000.0; "$1,250.50" → 1250.5.
- Percentage: a decimal fraction, not the percent figure. "6.5%" → 0.065; "6.875%" → 0.06875.
- Dates: ISO 8601 (YYYY-MM-DD). "March 4, 1985" → "1985-03-04".
- Loan terms: an integer number of months. "30 years" → 360.
- Approximate wording ("about", "approximately", "~") still counts as stated: drop the qualifier and keep the number. A range or a bare adjective ("2,200 to 2,600 sq ft", "spacious") does not state a single value: return null.
"""

# Item 1 is asserted verbatim by the tests; do not reword it.
_CATEGORICAL_CRITERIA = """\
Extraction criteria:
1. Return null for any field not explicitly stated in the document. Do not infer, default, or fabricate. A zero is a stated value: return 0 only when the document itself prints a zero for that item.
2. Keep income components separate. Base salary or regular wages go in base_monthly, bonuses in bonus_monthly, commissions in commission_monthly, overtime in overtime_monthly, and any other earnings (such as allowances) in other_monthly. Never fold one component into another, and never put a year-to-date figure in a *_monthly field; a year-to-date bonus goes in bonus_ytd.
3. Fill *_monthly fields and stated_monthly_total only from amounts the document states as monthly. Do not convert weekly, bi-weekly, semi-monthly, or annual amounts to monthly ones; return null instead.
4. Copy stated_monthly_total exactly as the document states it, even when it disagrees with the sum of the components. Do not correct the total, adjust a component, or add a balancing amount; a downstream validator reports the discrepancy.
5. When a categorical value does not fit any listed enum member, return "other" and write the document's own wording in the matching *_detail field. When the value is a listed member, the *_detail field is null.
6. Numeric fields receive JSON numbers, never strings: 5200.0, not "$5,200.00" or "5200".
7. Omit the property and loan sections entirely when the document does not describe them. Do not invent placeholder values to satisfy a section's required fields.
"""

_FEW_SHOT_EXAMPLES = """\
The examples below show the arguments to pass to the extraction tool. Their values are illustrative; never copy them into a real extraction.

<example name="clean-paystub">
<input>
Employee: Alicia Moreno
Pay Period: 03/01/2026 - 03/31/2026 (Monthly)
Base Salary            6,200.00
Bonus                    500.00    YTD 1,500.00
Commission               800.00
Overtime                 300.00
Car Allowance            200.00
Total Monthly Earnings 8,000.00
</input>
<reasoning>
The pay period is monthly and every component is printed on its own line, so each one maps directly to its own field. The car allowance is not base, bonus, commission, or overtime, so it belongs in other_monthly rather than being folded into base_monthly. The bonus line has two figures: the current one is bonus_monthly and the YTD one is bonus_ytd. The total is copied as stated.
</reasoning>
<output>
{"borrower": {"full_name": "Alicia Moreno"}, "income": {"base_monthly": 6200.0, "bonus_monthly": 500.0, "bonus_ytd": 1500.0, "commission_monthly": 800.0, "overtime_monthly": 300.0, "other_monthly": 200.0, "stated_monthly_total": 8000.0}}
</output>
</example>

<example name="missing-bonus">
<input>
Employee: Terrence Okafor
Pay Period: 02/01/2026 - 02/28/2026 (Monthly)
Base Salary            4,750.00
Overtime                 210.00
Total Monthly Earnings 4,960.00
</input>
<reasoning>
bonus_monthly and bonus_ytd are null because the document never mentions a bonus. Returning 0 is the tempting alternative, but a fabricated zero would tell the underwriter that the employer reported zero bonus, when in fact the document reported nothing. The components already add up to the total, but that is not a statement about bonus either. Commission and other earnings are null for the same reason.
</reasoning>
<output>
{"borrower": {"full_name": "Terrence Okafor"}, "income": {"base_monthly": 4750.0, "bonus_monthly": null, "bonus_ytd": null, "commission_monthly": null, "overtime_monthly": 210.0, "other_monthly": null, "stated_monthly_total": 4960.0}}
</output>
</example>

<example name="informal-square-footage">
<input>
Appraisal Summary
Subject: 91 Larkspur Lane, Dayton, OH 45419
Type: Converted barn residence
The home offers about 2,400 sq ft of living space above grade, plus a large unfinished basement.
Appraised Value: $312,000
</input>
<reasoning>
"about 2,400 sq ft" is an explicit statement of size in informal wording, so gross_living_area_sqft is the integer 2400. Returning the string "about 2,400 sq ft" would break the numeric field, and returning null would discard a stated value. The basement is not living area and has no stated size, so it is ignored. A converted barn matches no listed property type, so property_type is "other" with the document's wording in property_type_detail; choosing single_family would be a guess. Year built, occupancy, and HOA dues are not stated, so they are null.
</reasoning>
<output>
{"property": {"address": "91 Larkspur Lane, Dayton, OH 45419", "property_type": "other", "property_type_detail": "Converted barn residence", "occupancy_type": null, "occupancy_type_detail": null, "year_built": null, "gross_living_area_sqft": 2400, "hoa_dues_monthly": null, "appraised_value": 312000.0}}
</output>
</example>

<example name="total-mismatch">
<input>
Employee: Renee Castellano
Pay Period: 01/01/2026 - 01/31/2026 (Monthly)
Base Salary            5,000.00
Commission             1,100.00
Overtime                 250.00
Total Monthly Earnings 6,850.00
</input>
<reasoning>
The components add up to 6,350.00 but the document states 6,850.00. stated_monthly_total is 6850.0 because the field records what the document says, not what it should have said. Changing it to 6350.0, or inventing a 500.00 bonus or other amount to close the gap, would hide the discrepancy the underwriter needs to see. The validator compares the figures later; the extractor only reports them.
</reasoning>
<output>
{"borrower": {"full_name": "Renee Castellano"}, "income": {"base_monthly": 5000.0, "bonus_monthly": null, "bonus_ytd": null, "commission_monthly": 1100.0, "overtime_monthly": 250.0, "other_monthly": null, "stated_monthly_total": 6850.0}}
</output>
</example>
"""


def classifier_system_prompt() -> str:
    """System prompt for the classifier pass.

    Provided as-is — the classifier prompt isn't load-bearing for Exercise 3's
    LO. (You wrote and tested this in Exercise 2 against the placeholder
    extractor prompts; the rules above don't apply to classify.)
    """
    return (
        "You are a document classifier for a mortgage lender. You will receive "
        "the text of a single mortgage-related document and must call the "
        "`classify_document` tool exactly once with the document's type and a "
        "one-sentence reason describing the textual cues that drove the "
        "classification. Use `other` if the document is not one of the listed "
        "types or is too damaged to classify confidently."
    )


def extractor_system_prompt(doc_type: DocumentType) -> str:
    """Return the system prompt for the given document type's extractor.

    All extractor prompts share the same normalization rules and few-shot
    examples; the income-verification prompt additionally surfaces the full
    explicit categorical criteria block.
    """
    if doc_type is DocumentType.INCOME_VERIFICATION:
        return income_verification_system_prompt()

    intro = (
        f"You are a data extractor for a mortgage lender, reading a single {doc_type.value} "
        f"document. Call the `extract_{doc_type.value}` tool exactly once with the structured "
        "data, using null for any field the document does not explicitly state and omitting "
        "optional sections it does not describe. If the document is unreadable, call "
        "`flag_for_review` instead.\n\n"
    )
    return intro + NORMALIZATION_RULES + "\n" + _FEW_SHOT_EXAMPLES


def income_verification_system_prompt() -> str:
    """Return the income-verification extractor system prompt.

    This is the canonical extractor prompt: it contains the verbatim null-
    handling criterion as item #1, the numbered categorical criteria, the
    shared :data:`NORMALIZATION_RULES`, and four contrastive few-shot examples
    each with an inline ``<reasoning>`` block.
    """
    intro = (
        "You are a data extractor for a mortgage lender, reading a single income_verification "
        "document such as a paystub or employer letter. Call the `extract_income_verification` "
        "tool exactly once with the structured data. If the document is unreadable, call "
        "`flag_for_review` instead.\n\n"
    )
    return intro + _CATEGORICAL_CRITERIA + "\n" + NORMALIZATION_RULES + "\n" + _FEW_SHOT_EXAMPLES
