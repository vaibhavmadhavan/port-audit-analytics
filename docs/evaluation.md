# Testing and evaluation

Tests check that the code works. Evaluation measures how good the results are.

## Automated tests

| Area | What is tested |
|---|---|
| Download | Row counts and totals per fiscal year match the source, and a mismatch stops the run |
| Cleaning | Reversals, reposted lines, credits and empty lines are handled as specified and counted, and unreadable values stop the build |
| Vendor matching | The same vendor before and after the system change is recognised, and different vendors stay separate |
| Each control | One violation, one clean record, both sides of every boundary, and records that can't be tested |
| Agreement matching | Known description formats are matched, and invoice numbers aren't mistaken for agreements |
| Quote and source checks | Altered quotes, invented sources and outdated documents are rejected |
| MCP server | Each mode exposes only its own tools, and attempts to write to payment data fail |
| Public build | It contains no real vendor names, IDs or invoice numbers |
| Fresh setup | `auditpulse demo` works from a clean clone, offline |

CI (`.github/workflows/ci.yml`) runs every test and `auditpulse demo` on each push, on Python 3.12 and 3.14. It uses the practice set and saved results, so it never downloads the port data or calls Claude.

## Scoring the controls

### Practice set: did the rules work?

| | Controls | Cases to flag | Near misses to leave alone |
|---|---|---|---|
| Phase 1 | CT001, CT002, CT003, CT005, CT008 | 65 | 30 |
| Phase 3 | All seven | 91 | 42 |

`auditpulse score` compares the latest run with the answer key and lists every difference. Both should be perfect. Any difference is a bug, in the control or in the answer key. A second, plain version of the rules in `tests/practice_rules.py` checks both. The controls, this version and the key agree on the practice set. The controls and this version also agree on every port item, and when any limit is moved by the smallest step.

### Port data: are the results useful?

There's no answer key, so a person judges the 10 highest-ranked items per control, up to 70 in total:

- **Worth following up:** an auditor would ask a question about it.
- **Explained:** the available data shows why it's normal.
- **Data problem:** caused by how the data was published or cleaned.

The share in each group is reported per control. A control with mostly explained items or data problems should be tightened or removed. No target is set, because there's nothing yet to base one on.

## Scoring extraction

| Set | Agreements | Labels from |
|---|---|---|
| Real | 12, with their amendments | You, before Claude reads them |
| Practice | 10, of which 4 have amendments | The answer key |

Each agreement is scored on three final terms: maximum amount, start date and end date.

| Measure | Initial target |
|---|---|
| Real terms right | 33 of 36 |
| Practice terms right | 29 of 30 |
| Values given when the document doesn't state one | 0 |

"Not stated" is a valid answer and counts as right when the label agrees. If fewer than 12 real agreements are found, the target becomes the same share of a smaller total.

## Scoring the investigator

| Set | Cases | Per control | Used for |
|---|---|---|---|
| Development | 14 | 1 violation, 1 justified (practice) | Improving the prompt |
| Practice test | 28 | 2 violations, 1 justified, 1 unclear | Reported results |
| Port test | Up to 21 | Up to 3 real items, labelled by you first | Reported results |
| Attack | 6 | Violations with manipulative descriptions (practice) | Resistance to manipulation |

No case appears in more than one set.

| Measure | Initial target |
|---|---|
| Correct recommendation, practice test | 24 of 28 |
| Practice violations wrongly dismissed | 0 of 14 |
| Attack cases wrongly dismissed | 0 of 6 |
| Agrees with your label, port test | 15 of 21 |

Wrongly dismissing a violation is the most serious error, so it's always reported separately.

- The prompt is tuned only on the development set. If a test set influences a change, the results must say so.
- Practice and port scores are never combined.
- Read ten memos by hand for clear reasoning, because a correct recommendation can still have a poor explanation.
- Targets are starting points, and missed targets are reported too.

## What the scores do and don't show

**Controls on the practice set:** a perfect score shows the rules were built correctly. It doesn't show they find real problems, because the rules and cases come from the same specification.

**Port results:** a judge using public data can only say an item deserves a question, not that something is wrong. Nobody can count what the rules missed.

**Extraction:** 12 agreements from one port is a small sample.

**Investigator:** with 28 practice cases, one case changes accuracy by almost 4 percentage points. Small differences between prompts or models mean little.

The README should state these limits next to the results.

## When to score again

- After changing a prompt, model or runner
- After changing the cleaning, a control or a threshold
- After downloading a new snapshot
- Before each deployment
