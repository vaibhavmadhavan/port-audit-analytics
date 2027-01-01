# Aims, objectives and approach

## The problem

A port pays thousands of vendors every year. The Port of Los Angeles data used here has 247,958 payment lines worth $2.4 billion, and nobody can read them all. Simple rules help, but they raise two problems:

- **Too many alerts.** About 68% of the port's purchase orders are dated after their first invoice, so flagging every one would be useless.
- **Not enough context.** Whether a payment is a concern often depends on a contract, which rules can't read.

## Aim

Build a tool that finds the port payments most worth an auditor's attention, gathers the evidence for each one, and shows how reliable its results are.

## Objectives

| # | Objective | Measured by | Phase |
|---|---|---|---|
| 1 | Build a repeatable pipeline from the City's published data | Row count and total match the source for each fiscal year | 1 |
| 2 | Replace the current controls with ones the data can support | Every control reports what it tested, and none compares unrelated records | 1 |
| 3 | Produce a list short enough to review | Fewer than 1,000 items across the five payment controls, ranked by severity and amount | 1 |
| 4 | Let an auditor question the data in plain language | Share of 15 questions with known answers that Claude Code gets right, on each dataset, without being able to change payments | 2 |
| 5 | Explain each item with evidence that can be checked | Every saved memo passes the source and quote checks | 3 |
| 6 | Measure reliability honestly | Scores on planted cases and hand-labelled real items, with limits stated | 1, 2, 3 |
| 7 | Let others explore it safely | Public dashboard with no real vendor named beside a finding | 4 |
| 8 | Turn real agreements into terms that code can check | At least 33 of 36 key terms correct on 12 agreements | 5, optional |

## Approach

1. **Understand the data first.** Every rule was tried on the real payments before being written into the spec.
2. **Clean without hiding anything.** Raw data stays untouched, and each correction is counted and reported.
3. **Detect with code.** Rules are simple, repeatable and explainable.
4. **Rank by risk.** Severity and amount decide what an auditor sees first.
5. **Read with Claude.** It answers questions about the data and drafts a memo for each item it's asked to investigate. Extracting terms from agreements is an optional last phase.
6. **Check Claude with code.** Quotes must exist in the source, and sources must have been looked up.
7. **Leave the decision to a person.** An auditor confirms or dismisses each item.
8. **Measure on known answers.** A fictional practice set has planted problems, so misses and false alarms can be counted.

## Two datasets

| | Port data | Practice set |
|---|---|---|
| What it is | Real payments by the Port of Los Angeles | Fictional vendors and payments in the same format |
| Used for | Showing the tool on real, messy data | Measuring accuracy, automated tests and the public demo |
| Right answers known? | No, except for items labelled by hand | Yes |
| Stored in the repo? | No, a script downloads it | Yes |

## Who it's for

- **Auditors:** a short, ranked list with evidence attached.
- **Anyone assessing the project:** a working demo and honest accuracy figures.

## What it will not claim

- **A flagged item isn't wrongdoing.** Public data leaves out approvals, credits and correspondence that could explain it. Items are called "items to review".
- **It can't prove payments are correct.** Something the rules don't cover won't be flagged.
- **It isn't connected to the port or the City**, and will say so.

## Responsible use

- The source is public and licensed under CC BY 4.0. The README and dashboard will credit the Los Angeles City Controller.
- Real vendors are never named beside a finding in the public repo or dashboard. Hiding names alone isn't enough, because payment descriptions often contain them.
- Some payees may be individuals. Vendor tax IDs, postcodes and buyer IDs are never downloaded.
- Any real finding worth raising should go to the City Controller's office privately, after a person has checked it.

## Out of scope

RAG, multiple agents, user uploads, user accounts, and controls that need approval records.
