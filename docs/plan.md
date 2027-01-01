# Implementation plan

Status: phase 1 in progress, 1 January 2027. Done: the download, the cleaned tables, the practice set and the five controls. Next: scoring, the demo command, CI and a README.

This version replaces the generated vendor ledger with real payments from the Port of Los Angeles.

## Docs

| Doc | Covers |
|---|---|
| [aims.md](aims.md) | Problem, aim, objectives, approach and limits |
| [architecture.md](architecture.md) | Components, data flow, repo layout, design decisions |
| [data-model.md](data-model.md) | Source data, its quirks, cleaning rules, tables, practice set |
| [controls.md](controls.md) | The seven controls, with counts from the real data |
| [llm-design.md](llm-design.md) | MCP tools, agreement extraction, investigator, safety checks |
| [evaluation.md](evaluation.md) | Tests, scoring and what the scores can't prove |

## What happens to the original code

The restructure on 31 December 2026 removed four files and moved the other nine. Eight of the moved files have been rewritten. The last one still holds the old DataCo code, and nothing uses it until phase 3. Git keeps every old version.

**Removed**

| File | Reason |
|---|---|
| `etl/ingest.py` | Loads DataCo. A new download script replaces it. |
| `etl/generate_synthetic.py` | Its vendors, contracts and approvals link to nothing. The practice set replaces it. |
| `control_tests/test_weekend_payment.py` | All weekend payments fall on 7 third Saturdays, which looks like scheduled processing |
| `control_tests/test_teu_volume_mismatch.py` | No billing unit is per container, so there's nothing to compare |

**Moved**

| Old file | New file | What changes | Rewritten? |
|---|---|---|---|
| `etl/clean.py` | `clean/payments.py` | Keep the column-mapping approach; every column changes | **Done** |
| `quality/validator.py` | `quality/checks.py` | Keep the categories and report; add source totals and duplicate handling | **Done** |
| `control_tests/runner.py` | `controls/runner.py` | Keep the idea of running everything together; add run history and remove the path workaround | **Done** |
| `control_tests/test_duplicate_invoices.py` | `controls/ct001_duplicates.py` | Must use invoices and allow for cancellations | **Done** |
| `control_tests/test_rate_breach.py` | `controls/ct002_price_jumps.py` | Compares with past prices, because contract rates aren't available | **Done** |
| `control_tests/test_preapproval_payment.py` | `controls/ct003_late_purchase_orders.py` | No approval data, so it checks purchase order timing | **Done** |
| `control_tests/test_new_vendor_risk.py` | `controls/ct005_new_vendors.py` | Uses first payment, because there's no registration date | **Done** |
| `control_tests/test_contract_expiry.py` | `controls/ct006_after_agreement_end.py` | Uses end dates from real agreements. | Phase 3 |
| `control_tests/test_split_billing.py` | `controls/ct008_below_approval_limit.py` | Uses the port's $150,000 approval limit | **Done** |

DataCo leaves the project completely. The port data now shows the same skill, loading and cleaning messy outside data, and it fits the topic.

## Phase 1: Real data and controls

No LLM.

- [x] Restructure the repo into an installable package
- [x] Download the port data by fiscal year and check it against the source totals
- [x] Clean it and build the vendor, invoice, payment and purchase order tables
- [x] Build the practice set and its answer key, for the five phase 1 controls
- [x] Rewrite CT001, CT002, CT003, CT005 and CT008
- [x] Add run history, severity, amounts and stable item IDs
- [ ] Add tests, scoring, CI and a README

**Done when**
- [ ] `auditpulse demo` works offline on a fresh clone, using the practice set.
- [x] The downloaded data matches the source's row count and total for every fiscal year.
- [x] Practice results match the answer key: 65 cases flagged and 30 near misses left alone.
- [x] Port results are close to the counts in [controls.md](controls.md), and any difference is explained.

## Phase 2: MCP server

- [ ] Write the evidence lookups once, as ordinary Python functions
- [ ] Expose them through the MCP server in `explore`, `extract` and `investigate` modes
- [ ] Add the two save tools with their checks
- [ ] Write the script that starts a locked-down Claude Code session

**Done when**
- Claude Code can answer questions about a vendor, invoice or item.
- Tests confirm that writes to payment data, invented sources and altered quotes are all rejected.
- A locked-down session that is asked to read the answer key can't do it.

## Phase 3: Agreements

**Check first:** at least 12 real agreements must be found and readable. With 8 to 11, continue with a smaller sample and say so. With fewer than 8, use only the fictional agreements.

- [ ] Collect agreements and amendments from the candidate list
- [ ] Label their key terms by hand **before** running Claude
- [ ] Extract terms, then combine each agreement with its amendments in code
- [ ] Add CT006 (after the end date) and CT010 (above the maximum)

**Done when**
- Extraction has been scored against the hand labels.
- Practice results match the answer key for all seven controls: 91 flagged and 42 left alone.
- The report states how much spending the agreement controls cover.

## Phase 4: Investigator

- [ ] Write the investigation prompt and memo format
- [ ] Tune it on the 14 development cases only
- [ ] Label the real test items by hand, before reading any memos
- [ ] Run the test and attack cases
- [ ] Add `auditpulse review`

**Done when**
- All test results are in the README, whether or not they meet the targets.
- Every saved memo passes the source and quote checks.

## Phase 5: Dashboard and deployment

- [ ] Build the pages: overview, items, case detail, accuracy, data quality
- [ ] Add a public mode with full practice cases and only totals for the port data
- [ ] Add the source credit and the "not connected to the port" notice
- [ ] Deploy it read-only

**Done when**
- A visitor can follow a practice case from item to evidence to memo without instructions.
- An automated check confirms that the public build contains no real vendor names, IDs or invoice numbers.

## Phase 6 (optional): Live investigation

Visitors can investigate practice cases live. This is the first step that needs a paid API key.

- [ ] Add an API runner that uses the same prompts, lookups and checks
- [ ] Rescore, including a cheaper model
- [ ] Add a per-visitor limit and a monthly spending cap

## What I need from you

| Task | When | Why it has to be you |
|---|---|---|
| Download about 12 agreements in your browser | Any time before phase 3 | The port's document site blocks scripts |
| Label 3 key terms per agreement | Phase 3 | Scores need answers that didn't come from Claude |
| Judge up to 21 real items for the investigator test | Phase 4 | Same reason |
| Judge the top 10 items per control | Phase 4 | Shows whether the controls are useful in practice |

## Risks

| Risk | Response |
|---|---|
| Too few agreements can be found | Start looking during phase 1, and use the check at the start of phase 3 |
| A normal payment looks suspicious because public data is incomplete | Call them "items to review", state what's missing, and keep a person in charge |
| A real company is linked to a finding in public | Keep port results out of the repo and test the public build |
| The system change in 2024 creates false duplicates or new vendors | Match vendors by ID and name, and handle repeated rows explicitly |
| The source data changes daily | Work from a dated snapshot with a recorded fingerprint |
| Agreement numbers in descriptions are incomplete | Report coverage and treat matched spending as a minimum |
| The $150,000 limit changes or is misapplied | Confirmed on 1 January 2027 (see [below](#the-approval-limit-behind-ct008)). Check again before publishing results. |
| Pro usage limits interrupt LLM work | Work in small batches and skip saved results |

## The approval limit behind CT008

Checked on 1 January 2027. **$150,000 is the current limit**, and it has applied for the whole period the data covers.

| Point | Source |
|---|---|
| The Board may let the Executive Director sign contracts alone, up to an amount set by ordinance | [Charter Section 604(c)](https://codelibrary.amlegal.com/codes/los_angeles/latest/laac/0-0-0-3021) |
| That amount is $150,000 a year, for contracts of up to three years that aren't for personal services | [Administrative Code Section 10.1.1(c)](https://codelibrary.amlegal.com/codes/los_angeles/latest/laac/0-0-0-37925), last changed by [Ordinance 185,471](https://cityclerk.lacity.org/onlinedocs/2016/16-0093-S1_ord_185471_4-23-18.pdf) in April 2018 |
| For other contracts it is $150,000 in total, counting renewals and amendments | Section 10.1.1(a), last changed in November 2023 |
| In September 2025 the Mayor asked the Council to raise the port's limit to $5 million a year | [Mayor's letter](https://mayor.lacity.gov/sites/g/files/wph2066/files/2025-09/Executive%20Directive%20No.%2015%20-%20Letter%20to%20Council%20re_LAAC%20Amendments.pdf) |

- **Still $150,000 in October 2026:** a [copy of the code dated 27 October 2026](https://gocodebook.com/library/us/ca/los-angeles/administrative-code/division-10-contracts/chapter-1-contracts-general/article-1-contracts-requirements) shows no such increase. Check again before publishing results, because the request may still go through.
- **Not confirmed:** the code says what the Board *may* allow. The Board's own resolution is on the port's site, which blocks scripts. Its [April 2023 agenda](https://portoflosangeles.org/commission/agenda-archive-and-videos/agendas/2023/04132023-regular-agenda) describes a $150,000 limit, but I have only seen extracts in search results.

## Decisions to confirm

I'll use these defaults unless you change them.

| Decision | Default |
|---|---|
| Real results | Stay on your machine; only totals are published |
| Code licence | MIT. The data keeps its CC BY 4.0 licence. |
| Hosting | Streamlit Community Cloud. Check its limits before phase 5. |

## Working method

Work happens directly on `main`, in small commits. Each phase must meet its "done when" list before the next one starts. If a design changes during the build, the matching doc changes in the same commit.
