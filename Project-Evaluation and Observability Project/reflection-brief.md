# Reflection Brief — Evaluation and Observability Capstone

**Name:** Pal Kecskemeti
**Date:** 2026-12-17

> Ground every answer in your own run. When a question asks for a number, file name, or line, paste
> it from your artifacts — a reviewer should be able to find it. Answers that are correct in the
> abstract but cite nothing do not meet the bar. Keep it short and specific.

---

## 0. Environment

| Field | Value |
|---|---|
| OS & version | Debian GNU/Linux 13 (trixie) on WSL2 (kernel 6.18.40.1-microsoft-standard-WSL2), host Windows 11 Enterprise 10.0.26200 — `environment.txt` |
| Python version | Python 3.13.5 (all three venvs) |
| Date run | 2026-12-17 |
| Ran any system live? (which) | Yes. System 1: full test suite incl. 3 live tests, the `pipeline` run and the `extract` perturbation. System 2: the `--mode record` perturbation. All via the Vocareum gateway. System 3 ran offline only. |

---

## 1. Validated, routed pipeline

| Evidence | Value |
|---|---|
| Passing test count | **48 passed** with the key set (`01-policy-pipeline/tests.txt`, incl. 3 live tests); **45 passed, 3 skipped** without a key (`tests-offline-no-key.txt`) |
| Routing output file | `01-policy-pipeline/routing_decisions.json` (9 decisions; console in `pipeline-run.txt`) |
| auto_approve / human_review / spot_check counts | **1 / 6 / 2** (+ `"escalations": 1`, POL-2025-009) |

**1a. Retry boundary.** From your perturbation run (a required field removed), paste the escalation
record. How many API calls did the system make, and why is retrying a futile case worse than
escalating it?

> From `01-policy-pipeline/perturbation/extract-no-premium.txt` (premium block deleted from a copy of
> POL-2025-001):
> ```
> INFO HTTP Request: POST https://claude.vocareum.com/v1/messages "HTTP/1.1 200 OK"
> INFO validation_failed
> "category": "missing_source", "detected_pattern": "premium_amount_absent", "field": "premium_amount",
> "kind": "escalation", "reason": "Field 'premium_amount' returned null — the source document does
> not contain this information. Retry is futile; escalate to human review."
> ```
> **One** API call: a single `HTTP Request` line, and `retry.py` returns on `missing_source` before
> making another. The same thing happened inside the live pipeline. POL-2025-009 (`endorsements_absent`)
> escalated after one call, while POL-2025-010 (`premium_does_not_match_components`, category
> `consistency`) got its error fed back, was retried, and succeeded.
> Retrying a futile case is worse than escalating for three reasons. (1) Each retry feeds back the
> previous extraction and the validator's rejection of that field. When the fact isn't in the
> document, the only way to satisfy that feedback is to invent a plausible premium, so retries push
> the model toward fabrication. (2) It spends up to 3 more calls per document for nothing. (3) It delays the human
> who actually has to fetch the missing declaration page.

**1b. Reading the router.** Pick one `human_review` record from your routing output. Which of the
three signals (confidence, reviewer, integration) sent it to a human? If you had trusted the model's
confidence alone, what would have happened?

> `routing_decisions.json`, **POL-2025-001** (auto):
> `"decision": "human_review"`, `"reason": "reviewer_disagreement=['coverage_limit', 'endorsements']"`,
> `"fields_below_threshold": []`, `"integration_failures": []`. The confidence summary is all at or
> above the 0.90 threshold: `coverage_limit: 1.0`, `endorsements: 0.9`, the rest `1.0`.
> The **independent reviewer** (claude-sonnet-5) is the only signal that fired. On confidence alone
> this record would have been `auto_approve`d with `coverage_limit` self-rated **1.0**, the exact field
> a second model disputed. The same holds for POL-2025-002, -003, -008 and -010: 5 of the 6
> `human_review` records were sent by the reviewer with no low-confidence field. Only POL-2025-005 was
> caught by confidence (`fields_below_threshold=['endorsements']`, 0.85). Under a confidence-only gate,
> 8 of the 9 records (everything except POL-2025-005) would have entered the auto-approve pool. Only
> the stratified spot-check sample would have had a human look at any of them.

**1c. Where the aggregate lies.** Run the calibration snippet. Quote the one cell whose accuracy lags
its confidence, plus the overall figure. What does slicing by `policy_type × field` catch that a
single number hides?

> `01-policy-pipeline/calibration-report.txt`:
> ```
> umbrella  exclusions      n=2 conf=0.93 acc=0.00 brier=0.865
> OVERALL brier=0.291
> ```
> The other two cells are fine (`auto premium_amount … acc=1.00 brier=0.003`, `home deductible …
> acc=1.00 brier=0.010`), and 4 of 6 labels are correct, so the overall Brier of 0.291 reads as
> "moderately calibrated". Slicing shows the failure is concentrated in one place, not spread out:
> on umbrella exclusions the model is wrong *every time* while claiming 93% confidence. That cell
> also clears the 0.90 routing threshold, so confidence routing would auto-approve every wrong
> answer there. The slice says exactly where to lower the threshold or force review. The aggregate
> only says "somewhat off" and doesn't say where.

---

## 2. Schema-enforced two-pass extraction

| Evidence | Value |
|---|---|
| Passing test count | **25 passed** (`02-mortgage-extraction/tests.txt`); mypy `Success: no issues found in 11 source files`, ruff `All checks passed!` |
| Document run | `fixtures/documents/appraisal_informal_sqft.txt` → `02-mortgage-extraction/extract-run.txt` (also `missing-field-run.txt`, `discrepancy-run.txt`) |
| Classified type | `appraisal` (`classify: model=claude-haiku-4-5-20251001 in=2169 out=108 type=appraisal`, then `tool=extract_appraisal`); both income docs → `income_verification` |

**2a. Two guarantees.** Paste your discrepancy-run output. Tool use already forces valid JSON, yet the
validator still catches a bad sum. Why are these two different guarantees? Name one error each cannot
catch.

> `02-mortgage-extraction/discrepancy-run.txt` (`income_sum_mismatch.txt`, exit code 1):
> ```
> "base_monthly": 5416.67, "bonus_monthly": 1250.0, "commission_monthly": 2140.0,
> "overtime_monthly": 385.5, "other_monthly": 450.0, "stated_monthly_total": 10892.17
> "validation": {"consistent": false, "discrepancies": [{"field": "total_monthly_income",
>   "calculated": 9642.17, "stated": 10892.17, "delta": -1250.0}]}
> ```
> Tool use guarantees **shape**: every field is there with the right type. The validator guarantees
> **meaning across fields**: the components the model extracted add up to the total the document
> states. The JSON above is perfectly valid and still internally wrong by $1,250.
> - *Schema can't catch:* the sum mismatch above. Each number is a valid `number`.
> - *Validator can't catch:* a value that's wrong but doesn't take part in a sum.
>   `missing-field-run.txt` has `"base_monthly": 5673.08`, but the payslip says
>   `Pay Rate: $5,673.08 / bi-weekly` and `Annual Salary: $147,500.00`, which is about $12,291.67 a
>   month. A bi-weekly figure is labeled monthly, and since `stated_monthly_total` is `null` there's
>   nothing to cross-check, so the run reports `"consistent": true`. My live perturbation showed the
>   same blind spot: `"loan": {"amount": 0.0}` on a payslip that has no loan, also reported as
>   `"consistent": true`.

**2b. Refusing to fabricate.** Run on a document missing a field. Paste that field's output. Why null
instead of an invented value? Point to the schema choice that allows it.

> `02-mortgage-extraction/missing-field-run.txt` (`income_missing_bonus.txt`, a Meridian payslip
> whose earnings lines are only Regular Salary / Holiday Pay / PTO):
> ```
> "bonus_monthly": null,
> "bonus_ytd": null,
> "commission_monthly": null,
> "overtime_monthly": null,
> ```
> `schema.py` declares these fields with the union-type idiom, e.g.
> `"base_monthly": {"type": ["number", "null"]}`. Its docstring says this is "so the model can return
> `null` for absent fields rather than fabricating values". Because `null` is valid, the model has an
> honest answer when there's no bonus. If the field were a required plain `number`, the schema would
> *demand* a number, and a mortgage underwriter can't tell an invented `0.0` from a real "no bonus".
> `null` also feeds the validator properly: `calculated_monthly_total` only sums what's present.
> My live perturbation showed the opposite case. `loan.amount` is declared `{"type": "number"}` and
> required. Once the live model emitted a `loan` object for a payslip, the schema forced a number,
> and it returned `"amount": 0.0` (`perturbation/record-corrected-total.txt`). A non-nullable field
> made fabrication the only valid output.

**2c. Normalization.** Quote one field where the source text and extracted value differ in format
("about 2,400 sq ft" → `2400`). Why normalize at extraction time rather than downstream?

> Source, `appraisal_informal_sqft.txt` line 37: `Gross Living Area:   approximately 2,400 sq ft
> (above-grade finished)`. Extracted (`extract-run.txt`): `"gross_living_area_sqft": 2400`. The
> hedge word, thousands separator and unit are stripped into an `integer`, as the schema requires
> (`"gross_living_area_sqft": {"type": ["integer", "null"]}`).
> Normalizing at extraction time means the document is still in view while the format is resolved.
> The model can see "approximately", that it's above-grade GLA and not the `~900 sq ft` basement or
> the `20,037 sq ft` lot, and that the unit is sq ft. Downstream code only gets a string and would
> need regexes for every phrasing ("~2,400", "2.4k sf", "approx. 2400 SF"), copied into every
> consumer. One typed value at the boundary means every later check (LTV, comps, the validator)
> works on numbers, and schema enforcement rejects the format at the moment it can still be fixed.

---

## 3. Multi-source synthesis

| Evidence | Value |
|---|---|
| Passing test count | **34 passed** (`03-supply-chain/tests.txt`); mypy `Success: no issues found in 8 source files`, ruff `All checks passed!` |
| Briefing file | `03-supply-chain/briefing.md` (console: `investigation-run.txt`; timeout: `briefing-timeout.md`, `timeout-run.txt`) |
| Section the conflict landed in | **Contested**: `### on_time_delivery_rate _[2 sources, conflicting]_ ⚠️ ESCALATE` |

**3a. Annotate, don't arbitrate.** Quote one conflicting-metric pair from your briefing — both values,
sources, dates. Give one way a reader is better served by the preserved conflict than by a single
reconciled number.

> `03-supply-chain/briefing.md`, Contested:
> ```
> ### on_time_delivery_rate  _[2 sources, conflicting]_  ⚠️ ESCALATE
> - escalation: high-impact metric is contested across sources
>     - 95.0 percent — supplier_audit (as of 2026-04-10)
>     - 78.0 percent — logistics (as of 2026-04-05)
> ```
> Averaging these (about 86.5%) would give a number that *neither* source reported. The *gap* is the
> finding: the supplier's self-reported audit says 95%, while our own shipment ledger shows 11 late
> out of 50 (`late_shipment_count … 11.0 shipments — logistics`). A buyer who sees both values with
> their sources knows what to do next: challenge the supplier's audit against our shipment records,
> and weight the logistics figure for planning because it comes from our own data. One reconciled
> number hides that a supplier may be overstating performance, and it drops the escalation trigger.
> My perturbation (`perturbation/investigation-audit-85.txt`) shows how fragile that trigger is. At
> 85 vs 78 the gap is within `REL_TOL = 0.10`, so the pair becomes
> `_[corroborated across 2 sources]_` and the ESCALATE flag disappears. Both values are still
> printed with attribution, which is what lets a careful reader overrule the classifier.

**3b. Source goes dark.** Run with `--simulate-timeout`. Paste the part of the briefing showing the
failed source. How is "unreachable" handled differently from "nothing to report," and why does the run
still finish?

> `03-supply-chain/timeout-run.txt` (exit code 0):
> ```
> > Sources unavailable: logistics unavailable (timeout)
> ## Incomplete
> ### late_shipment_count  _[missing source: timeout reading logistics]_
> - missing source: timeout reading logistics
>
> ### production_capacity_utilization  _[missing source: no source reported this metric]_  ⚠️ ESCALATE
> - missing source: no source reported this metric
> ```
> The two Incomplete entries show the difference. "Unreachable" is `timeout reading logistics`: we
> *tried and failed*, so a real value probably exists and re-running might fill it. "Nothing to report"
> is `no source reported this metric`: every source answered and none covered it, which is a genuine
> coverage gap. The run still finishes because the coordinator records the reader's timeout as
> data (an `unavailable` reason) instead of raising. Three of four sources answering is still a
> useful briefing, and the gap is stated at the top.
> What I'd flag from my own diff (`briefing.md` vs `briefing-timeout.md`): with logistics gone,
> `on_time_delivery_rate` moves from Contested to **Well-Established**
> `_[single source only]_ … 95.0 percent — supplier_audit`. Its escalation is dropped, and Contested
> reads `_none_`. The failure is annotated at the source level, but not on the metric that lost its
> contradicting source.

**3c. Dates as a guardrail.** Quote two claims about the same supplier with different dates. How does
requiring a date stop a time difference from reading as a contradiction?

> From `briefing.md`:
> `95.0 percent — supplier_audit (as of 2026-04-10)` and `78.0 percent — logistics (as of 2026-04-05)`,
> plus the news claim `A 72-hour dockworker strike at the Port of Long Beach beginning March 16, 2026
> stranded Meridian Components' inbound container shipments … (industry_news, 2026-03-17)`.
> Requiring a date on every claim lets a reader check the obvious innocent explanation, "the numbers
> come from different times," before calling it a conflict. Here the dates rule that out. Both
> on-time figures were produced 5 days apart, after Q1 closed, and both describe Q1 2026
> (`audit.json` `"period": "Q1 2026"`; the logistics rows carry `collection_date 2026-04-05`). The
> mid-March strike doesn't explain the gap either: 10 of the 11 late shipments in `logistics.csv` were
> promised before March 16 (e.g. `SHP-26Q1-041 … promised 2026-01-28, delivered 2026-02-01`). Because
> the dates line up, the Contested label is earned, not an artifact of timing. If one figure had been
> Q4 2025 and the other Q1 2026, the dates would show a *trend*, and the reader wouldn't mistake it
> for a contradiction.

---

## 4. Synthesis

**4a. One principle.** Name the single moment in your runs (system + artifact) where *evaluate the
output, don't trust the model's word* most clearly caught something a trusting design would have
shipped.

> **System 1, `routing_decisions.json`, POL-2025-001.** The extractor rated every field at or above
> 0.90 (`coverage_limit: 1.0`), so a confidence-gated design ships it straight to `auto_approve`. The
> independent reviewer disagreed on `coverage_limit` and `endorsements`, and the deterministic router
> sent it to `human_review`. That pattern repeated in 5 of the 6 human-review records in my run, so it
> wasn't a fluke. It's what the reviewer signal is there for.

**4b. Confidence ≠ correctness.** Pick the system where this mattered most, and explain why using
something you observed.

> **System 1.** In my live pipeline run the model's self-rated confidence flagged exactly one record
> (POL-2025-005, `endorsements: 0.85`). The reviewer flagged five more where the extractor reported
> confidence between 0.9 and 1.0. The calibration report shows why that matters:
> `umbrella exclusions n=2 conf=0.93 acc=0.00`. The model can be confident and wrong every time on a
> given slice, and it stays above the 0.90 routing threshold. Confidence is still useful as *one*
> of three independent signals (it did catch POL-2025-005). As the only gate it would have let 8 of 9
> records through to auto-approve, 5 of them disputed by the reviewer.

**4c. Apply it.** Describe a real workflow where an LLM pulls structured results from messy input.
Which pattern — validated retry with escalation, independent review with deterministic routing, or
provenance-preserving conflict annotation — would you reach for first, and what would you instrument
to know when it broke?

> **Workflow:** pulling vendor invoices (PDF/OCR'd email attachments) into AP line items: vendor,
> invoice number, line items, tax, total, due date. I'd start with **validated retry with
> escalation**. Invoices have checkable arithmetic (lines + tax = total, like the mortgage validator),
> and a missing PO number or due date has to go to a person, not get invented (the POL-2025-009 /
> `premium_amount_absent` behavior). After that I'd add deterministic routing with an independent
> reviewer for high-value invoices.
> **What I'd instrument**, based on what these runs showed:
> 1. **Escalation and retry rate by error category and vendor**, like `pattern_summary` in
>    `pipeline-run.txt`. A spike in `missing_source` for one vendor means their template changed.
> 2. **Fields where null or zero is suspicious.** My live mortgage run returned `"amount": 0.0` and
>    passed validation, so I'd alert on `0.0` in fields that are never legitimately zero.
> 3. **Sliced calibration** (vendor × field) from a weekly human-labeled sample, because the overall
>    Brier hid `acc=0.00` in one cell.
> 4. **A scheduled live-vs-recorded drift check.** Recorded fixtures froze `property: null` while the
>    live model now emits an invented property block, and only a live re-run surfaced that.
> 5. **Source-health annotations on metrics, not just runs.** The supply-chain timeout showed that a
>    run can finish "successfully" while quietly upgrading a contested number to "well-established".
