# Perturbation Log

For each system, make one deliberate change to an input or configuration, predict the outcome, run
it, and record what actually happened. See the starters in the Instructions, or design your own (your
own experiment earns more credit).

---

### System 1 — validated, routed pipeline

- **Change I made (file + what I changed):** I copied `data/policies/POL-2025-001.txt` to
  `01-policy-pipeline/perturbation/POL-2025-001-no-premium.txt` and deleted its three-line
  `PREMIUM SUMMARY` block (`Total Policy Premium .... $ 1,847.62`, `Payment Plan: Semi-Annual`).
  The premium is now absent from the document. No other line changed.
- **Command I ran (live API):**
  `.venv/bin/policy-extractor extract ../01-policy-pipeline/perturbation/POL-2025-001-no-premium.txt --policy-id POL-2025-001`
  (full path in `01-policy-pipeline/perturbation/extract-no-premium.txt`).
  Contrast run: the same command on the unmodified `data/policies/POL-2025-001.txt` →
  `01-policy-pipeline/perturbation/extract-original.txt`.
- **What I predicted:** The model returns `premium_amount: null` instead of guessing. The validator
  files that as `missing_source`. The retry loop escalates after one API call instead of spending
  three retries, and the process exits non-zero.
- **What actually happened (paste the key output line):** One `HTTP Request: POST
  https://claude.vocareum.com/v1/messages "HTTP/1.1 200 OK"` line, then `validation_failed`, then:
  ```
  "category": "missing_source",
  "detected_pattern": "premium_amount_absent",
  "field": "premium_amount",
  "kind": "escalation",
  "reason": "Field 'premium_amount' returned null — the source document does not contain this information. Retry is futile; escalate to human review."
  [exit code: 1]
  ```
  The offline test for the same behavior passes too:
  `test_ac_01_04_missing_source_halts_immediately PASSED` (`01-policy-pipeline/retry-tests.txt`,
  line 25), which asserts `client.call_count == 1`.
- **How this differs from the unperturbed run:** On the original document the same command makes
  one call and returns `"kind": "extraction"`, `"premium_amount": 1847.62`, `"retry_count": 0`,
  exit code 0. The perturbed run also makes exactly one call, but it ends in an escalation record
  instead of a number. No value was invented, and no retries were spent on information that can't
  appear. The bundled pipeline run shows the same split: POL-2025-009 (no endorsements) escalated
  after one call (`"endorsements_absent" … "categories": ["missing_source"]`). POL-2025-010 failed a
  *consistency* check, was retried with the error appended, and then succeeded
  (`"premium_does_not_match_components" … "categories": ["consistency"]`). In `pipeline-run.txt` the
  two `validation_failed` lines (14:54:25 and 14:54:28) are 009's single attempt and 010's first
  attempt. 010 then makes a retry call (14:54:32) and a review call (14:54:35). The difference is the error category: retry only when another
  attempt could fix it.

---

### System 2 — schema-enforced two-pass extraction

- **Change I made (file + what I changed):** I copied `fixtures/documents/income_sum_mismatch.txt`
  to `02-mortgage-extraction/perturbation/income_total_corrected.txt`. I changed the stated total in
  two places so it equals the line items:
  `TOTAL MONTHLY EARNINGS 10,892.17 → 9,642.17` and `Gross Earnings (Monthly) 10,892.17 → 9,642.17`.
  The five line items stay the same (5,416.67 + 2,140.00 + 1,250.00 + 385.50 + 450.00 = 9,642.17).
- **Command I ran (live API, record mode):**
  `.venv/bin/mortgage-extract ../02-mortgage-extraction/perturbation/income_total_corrected.txt --mode record`
  The two responses it recorded were moved out of the repo's `fixtures/recorded_responses/` into
  `02-mortgage-extraction/perturbation/recorded_responses/` (`2ce6655a89e15225.json` = classify,
  `43e168b16c7461b4.json` = extract).
- **What I predicted:** Classified as `income_verification`. Same five components,
  `stated_monthly_total: 9642.17`, `"consistent": true`, empty discrepancies, exit code 0.
- **What actually happened (paste the key output line):**
  ```
  "stated_monthly_total": 9642.17
  "validation": { "consistent": true, "discrepancies": [] }
  [exit code: 0]
  ```
  The prediction held for the income block. The live call also gave something I didn't predict:
  ```
  "property": { "address": "188 Cedar Ridge Lane, Apt 4B, Charlotte, NC 28269",
                "property_type": "other", "property_type_detail": "Apartment", ... },
  "loan":     { "amount": 0.0, ... }
  ```
  The recorded run on the near-identical original document had `"property": null, "loan": null`.
- **How this differs from the unperturbed run:** The unperturbed
  `income_sum_mismatch.txt` (`discrepancy-run.txt`) gives `"consistent": false` with
  `{"field": "total_monthly_income", "calculated": 9642.17, "stated": 10892.17, "delta": -1250.0}`
  and exit code 1. Changing only the stated total flips the validator to consistent, which shows
  the check reads the document's own arithmetic, not the model's opinion. The drift between live and
  recorded output matters too. The employee's home address became a "property", and the
  non-nullable `loan.amount` (`"type": "number"`, required) was filled with a made-up `0.0`. The
  validator still passed, because it only checks the income sum. Recorded fixtures freeze one
  sample of model behavior, so a live re-run is the only way to see this kind of regression.

---

### System 3 — multi-source synthesis

- **Change I made (file + what I changed):** I copied `data/` to `03-supply-chain/perturbation/data/`
  and edited `meridian/audit.json` so the supplier's self-reported on-time delivery is 85% instead of
  95% (`"value": 95 → 85` and the matching sentence). The logistics CSV (78% on-time), the
  quality DB and the news articles are unchanged.
- **Command I ran:**
  `.venv/bin/supply-chain-investigate meridian --offline --data-root ../03-supply-chain/perturbation/data`
  → `03-supply-chain/perturbation/investigation-audit-85.txt`.
  I also ran the suggested starter: `meridian --offline` vs `meridian --offline --simulate-timeout`
  (`investigation-run.txt` vs `timeout-run.txt`).
- **What I predicted:** `synthesis.py` treats values within `REL_TOL = 0.10` as agreeing:
  (85 − 78) / 85 = 8.2% < 10%. So the on-time conflict should leave Contested, show up as
  Well-Established "corroborated", and lose its ESCALATE flag, even though a 7-point on-time gap is
  material to a buyer.
- **What actually happened (paste the key output line):**
  ```
  ## Well-Established
  ### on_time_delivery_rate  _[corroborated across 2 sources]_
      - 85.0 percent — supplier_audit (as of 2026-04-10)
      - 78.0 percent — logistics (as of 2026-04-05)
  ## Contested
  _none_
  ```
- **How this differs from the unperturbed run:** Unperturbed (`briefing.md`):
  `## Contested / ### on_time_delivery_rate _[2 sources, conflicting]_ ⚠️ ESCALATE`,
  `95.0 percent — supplier_audit (as of 2026-04-10)` vs `78.0 percent — logistics (as of 2026-04-05)`.
  Both values are still shown with source and date, so provenance survives. But the
  *classification* and the *escalation* come from a single relative-tolerance constant, and
  that constant can't tell a 7-point on-time gap from noise. The timeout starter shows a related
  gap. With logistics down, `on_time_delivery_rate` shows as
  `_[single source only]_ … 95.0 percent — supplier_audit` under **Well-Established** with no ESCALATE.
  Only `late_shipment_count` lands in Incomplete (`missing source: timeout reading logistics`).
  The run finishes and announces `> Sources unavailable: logistics unavailable (timeout)`. Still, a
  reader who skims the sections sees the supplier's own claim as "well-established" and no
  contested item.
