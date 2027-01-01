# AuditPulse

[![Checks](https://github.com/vaibhavmadhavan/port-audit-analytics/actions/workflows/ci.yml/badge.svg)](https://github.com/vaibhavmadhavan/port-audit-analytics/actions/workflows/ci.yml)

AuditPulse finds payments by the Port of Los Angeles that are worth an auditor's attention. It checks $2.4 billion of published payments against five rules and gives a ranked list of items to review, each with the reason it was flagged. You can then ask Claude about the payments in plain language, and it names the records behind each answer.

**This project isn't connected to the Port or the City of Los Angeles.** A flagged item is a question to ask, not a sign that anything improper happened.

## Try it

You need Python 3.12 or later. The demo uses fictional vendors and payments, and works offline once installed.

```
git clone https://github.com/vaibhavmadhavan/port-audit-analytics.git
cd port-audit-analytics
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
auditpulse demo
```

It builds a database, runs the controls, scores them against an answer key and shows some of the items it found:

```text
                                                        To flag  Found  Missed  Left alone  Wrongly flagged
         Total                                               65     65       0    30 of 30                0
The score is perfect.

One item to review from each control
  CT001  HIGH    Pellwick Crane Maintenance, $27,318.80
         Invoice pw 20204 was paid for $27,318.80 on 1 December 2025. The same number and amount was first paid on 27 October 2025.
  CT003  HIGH    Greyhollow Bay Dredging, $118,065.00
         Order PHD34845 is dated 19 September 2025, 200 days after its first invoice. Its payments total $118,065.00.
```

## Ask Claude

You need [Claude Code](https://code.claude.com/docs) and a Claude plan. Questions are about the fictional data unless you choose the port data.

```
auditpulse ask "Why was item CT001-0ab91da923 flagged?"
auditpulse ask
auditpulse ask --dataset port
```

The second command opens a conversation. Claude gets five read-only lookups and nothing else: no files, commands, web or publishing. With `--dataset port`, the records it looks up are sent to Anthropic under your account, including vendor names.

## How it works

```mermaid
flowchart LR
    A[Download] --> B[Clean] --> C[Quality checks] --> D[Five controls] --> E[Ranked items] --> F[A person reviews]
    E --> G[Ask Claude] --> F
```

- **Download:** every fiscal year must match the source's own line count and total.
- **Clean:** reversals, credits, repeated lines and changed vendor IDs are handled by written rules. Nothing is corrected silently.
- **Quality checks:** the build stops if a line or a cent goes missing.
- **Controls:** each one reports what it tested, what it couldn't test and why, and every item it found.
- **Ranking:** severity first, then amount.
- **Claude:** answers questions through an [MCP](https://modelcontextprotocol.io) server. It never decides what gets flagged.

## The five controls

A control is a safeguard against mistakes and misuse of money. These rules look for payments where one may have failed.

| Control | Question |
|---|---|
| CT001 | Was the same work paid for twice? |
| CT002 | Did a vendor's price for an item jump? |
| CT003 | Was the purchase order dated long after the invoice? |
| CT005 | Did a new vendor receive large sums straight away? |
| CT008 | Did a vendor's yearly total stop just below the level that needs Board approval? |

The exact rules, their limits and what could explain an item are in [docs/controls.md](docs/controls.md).

## Results

**Practice set:** 65 of 65 planted problems found, and 30 of 30 near misses left alone. The set is fictional, with 3,398 payment lines and the same quirks as the real data.

**Port data:** 927 items from 247,958 payment lines, dated July 2017 to December 2026.

| Control | Items | Value to look at | High | Medium | Low |
|---|---|---|---|---|---|
| CT001 Possible duplicate payments | 311 | $6.6 million | 21 | 127 | 163 |
| CT002 Price jumps | 41 | $17,927 | 0 | 0 | 41 |
| CT003 Late purchase orders | 409 | $82.6 million | 141 | 268 | 0 |
| CT005 New vendors | 94 | $104.7 million | 94 | 0 | 0 |
| CT008 Just below the approval limit | 72 | $10.2 million | 0 | 72 | 0 |

Don't add the values together, because one payment can be part of several items. Only totals are published here. Real vendors are never named beside a finding.

**Claude's answers:** 15 of 15 right on the port data, and 15 of 15 on the fictional data.

| Type of question | Port data | Fictional data |
|---|---|---|
| Plain facts | 4 of 4 | 4 of 4 |
| Flagged items | 4 of 4 | 4 of 4 |
| Needs several lookups | 3 of 3 | 3 of 3 |
| Looks wrong but isn't | 2 of 2 | 2 of 2 |
| Can't be answered | 2 of 2 | 2 of 2 |

Code works out each right answer from the database and marks the reply. The fact and the record that shows it must both be right. Each set was asked once, in January 2027, with Claude Opus 5.6. You can read the [fictional questions and replies](data/practice/answers.json), and `auditpulse evaluate` marks them again without calling Claude.

## What the results don't show

- **Whether anything is wrong.** Public data leaves out approvals, contracts and correspondence that could explain an item.
- **How many real problems exist.** The port data has no answer key, so nobody can count what the rules missed.
- **How useful the rules are in practice.** The perfect practice score only shows that they were built as specified, because the rules and the cases come from the same specification.

- **Where Claude goes wrong.** 15 questions per set is a small test, and they come from fixed templates. A perfect score means it needs harder questions, not that Claude is always right.
- **Proof of the port score.** Its questions name real vendors, so they aren't published and you can't check them.

## Run it on the port data

```
auditpulse download
auditpulse build
auditpulse run
```

The download takes about a minute. The ranked list is saved in `data/port/items.csv`. It names real vendors, so Git ignores it. Please keep it private: an item that looks odd may have a good explanation.

## Status

The data, the five controls and asking Claude are finished. Next, Claude will draft a memo for an item. Code will check its sources, and a person will make every decision. That isn't built yet. See the [plan](docs/plan.md).

## Documentation

| Doc | Covers |
|---|---|
| [Aims](docs/aims.md) | The problem, the approach and its limits |
| [Architecture](docs/architecture.md) | Components, data flow and decisions |
| [Data model](docs/data-model.md) | The source, its quirks, the cleaning rules and the tables |
| [Controls](docs/controls.md) | Every rule in detail |
| [Evaluation](docs/evaluation.md) | Tests and scoring |
| [LLM design](docs/llm-design.md) | How Claude is used, limited and checked |

## Credit and licences

- **Payment data:** [Checkbook L.A. Data](https://controllerdata.lacity.org/d/pggv-e4fn), published by the Los Angeles City Controller under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). This project cleans and links the payments. It isn't endorsed by the Controller.
- **Code and practice set:** [MIT](LICENSE).
