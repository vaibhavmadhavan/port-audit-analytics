# Implementation plan

Status: phase 2 finished, 2 January 2027. Next: phase 3, memos.

This version replaces the generated vendor ledger with real payments from the Port of Los Angeles.

## Docs

| Doc | Covers |
|---|---|
| [aims.md](aims.md) | Problem, aim, objectives, approach and limits |
| [architecture.md](architecture.md) | Components, data flow, repo layout, design decisions |
| [data-model.md](data-model.md) | Source data, its quirks, cleaning rules, tables, practice set |
| [controls.md](controls.md) | The five controls, with counts from the real data, and two optional ones |
| [llm-design.md](llm-design.md) | MCP tools, agreement extraction, investigator, safety checks |
| [evaluation.md](evaluation.md) | Tests, scoring and what the scores can't prove |

## What happens to the original code

The restructure on 31 December 2026 removed four files and moved the other nine. Eight of the moved files have been rewritten. The ninth was removed on 1 January 2027, because the control it was kept for is now optional. Git keeps every old version.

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
| `control_tests/test_contract_expiry.py` | None | CT006 needs end dates from real agreements, so it would be written from scratch | Removed, phase 5 |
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
- [x] Add tests, scoring, CI and a README

**Done when**
- [x] `auditpulse demo` works offline on a fresh clone, using the practice set.
- [x] The downloaded data matches the source's row count and total for every fiscal year.
- [x] Practice results match the answer key: 65 cases flagged and 30 near misses left alone.
- [x] Port results are close to the counts in [controls.md](controls.md), and any difference is explained.

The order changed on 1 January 2027, to go deeper on fewer things. Agreements moved from third to an optional fifth phase, because they need the most work by hand and the project is complete without them.

## Phase 2: Ask Claude about the data

Built and measured on the port data. The public demo uses the practice set.

- [x] Write five evidence lookups once, as ordinary Python functions
- [x] Connect them to Claude Code through an MCP server
- [x] Start Claude Code with the lookups and nothing else (moved here from phase 3, because the score means nothing if Claude can open the answer key)
- [x] Write 15 questions with known answers for each dataset, and count how many Claude gets right

**Done when**
- [x] Claude Code can answer questions about a vendor, invoice or item, and says which records it used.
- [x] Tests confirm that payment data can't be changed, and that every shortened list says what it left out.
- [x] A locked-down session that is asked to read the answer key can't do it.
- [x] The question score is in the README, whatever it is.

## Phase 3: Memos

- [ ] Add the tool that saves a memo, with its source and quote checks
- [ ] Write the investigation prompt and memo format
- [ ] Tune it on the 10 development cases only
- [ ] Label the real test items by hand, before reading any memos
- [ ] Run the test and attack cases
- [ ] Add `auditpulse review`

**Done when**
- Tests confirm that invented sources and altered quotes are rejected.
- All test results are in the README, whether or not they meet the targets.
- Every saved memo passes the source and quote checks.

## Phase 4: Dashboard and deployment

- [ ] Build the pages: overview, items, case detail, accuracy, data quality
- [ ] Add a public mode with full practice cases and only totals for the port data
- [ ] Add the source credit and the "not connected to the port" notice
- [ ] Deploy it read-only

**Done when**
- A visitor can follow a practice case from item to evidence to memo without instructions.
- An automated check confirms that the public build contains no real vendor names, IDs or invoice numbers.

## Phase 5 (optional): Agreements

**Check first:** at least 12 real agreements must be found and readable. With 8 to 11, continue with a smaller sample and say so. With fewer than 8, use only the fictional agreements.

- [ ] Collect agreements and amendments from the candidate list
- [ ] Label their key terms by hand **before** running Claude
- [ ] Add the two agreement lookups, and the tool that saves terms with its checks
- [ ] Extract terms, then combine each agreement with its amendments in code
- [ ] Add CT006 (after the end date) and CT010 (above the maximum)

**Done when**
- Extraction has been scored against the hand labels.
- Practice results match the answer key for all seven controls: 91 flagged and 42 left alone.
- The report states how much spending the agreement controls cover.

## Phase 6 (optional): Live investigation

Visitors can investigate practice cases live. This is the first step that needs a paid API key.

- [ ] Add an API runner that uses the same prompts, lookups and checks
- [ ] Rescore, including a cheaper model
- [ ] Add a per-visitor limit and a monthly spending cap

## What I need from you

| Task | When | Why it has to be you |
|---|---|---|
| Judge the top 10 items per control | Phase 3 | Shows whether the controls are useful in practice |
| Judge up to 15 real items for the memo test | Phase 3 | Scores need answers that didn't come from Claude |
| Download about 12 agreements in your browser | Only for phase 5 | The port's document site blocks scripts |
| Label 3 key terms per agreement | Only for phase 5 | Scores need answers that didn't come from Claude |

## Risks

| Risk | Response |
|---|---|
| Too few agreements can be found | Phase 5 is optional, and starts with a check |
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

## Decisions

**Confirmed**

- The code and the practice set use the MIT licence. The port data keeps its CC BY 4.0 licence.
- Claude may look up port payments, but only when you choose the port data. The practice set is the default.

**To confirm:** I'll use these defaults unless you change them.

| Decision | Default |
|---|---|
| Real results | Stay on your machine; only totals are published |
| Hosting | Streamlit Community Cloud. Check its limits before phase 4. |
| Agreements | Optional, after the dashboard |

## Working method

Work happens directly on `main`, in small commits. Each phase must meet its "done when" list before the next one starts. If a design changes during the build, the matching doc changes in the same commit.
