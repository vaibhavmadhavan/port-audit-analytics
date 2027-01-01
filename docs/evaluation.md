# Testing and evaluation

Tests check that the code works. Evaluation measures how good the results are.

## Automated tests

| Area | What is tested |
|---|---|
| Download | Row counts and totals per fiscal year match the source, and a mismatch stops the run |
| Cleaning | Reversals, reposted lines, credits and empty lines are handled as specified and counted, and unreadable values stop the build |
| Vendor matching | The same vendor before and after the system change is recognised, and different vendors stay separate |
| Each control | One violation, one clean record, both sides of every boundary, and records that can't be tested |
| Quote and source checks | Altered quotes, invented sources and outdated documents are rejected |
| Lookups | Totals, filters and records match separate SQL, every record has an ID, and shortened lists say what they left out |
| MCP server | It offers only the five lookups, mistakes return a helpful error, and the database can't be changed |
| Asking Claude | The session starts locked down, stops if it has any other tool, and stops if an API key is set. A stand-in replaces Claude Code. |
| Questions | Every right answer agrees with the lookups, and the marking rejects wrong facts and wrong records |
| Rule wording | The text Claude reads about each control is the same as in [controls.md](controls.md) |
| Public build | It contains no real vendor names, IDs or invoice numbers |
| Fresh setup | `auditpulse demo` works from a clean clone, offline |

CI (`.github/workflows/ci.yml`) runs every test and `auditpulse demo` on each push, on Python 3.12 and 3.14. It uses the practice set and saved results, so it never downloads the port data or calls Claude.

## Scoring the controls

### Practice set: did the rules work?

| | Controls | Cases to flag | Near misses to leave alone |
|---|---|---|---|
| Phase 1 | CT001, CT002, CT003, CT005, CT008 | 65 | 30 |
| Phase 5, optional | All seven | 91 | 42 |

`auditpulse score` compares the latest run with the answer key and lists every difference. Both should be perfect. Any difference is a bug, in the control or in the answer key. A second, plain version of the rules in `tests/practice_rules.py` checks both. The controls, this version and the key agree on the practice set. The controls and this version also agree on every port item, and when any limit is moved by the smallest step.

### Port data: are the results useful?

There's no answer key, so a person judges the 10 highest-ranked items per control, up to 50 in total:

- **Worth following up:** an auditor would ask a question about it.
- **Explained:** the available data shows why it's normal.
- **Data problem:** caused by how the data was published or cleaned.

The share in each group is reported per control. A control with mostly explained items or data problems should be tightened or removed. No target is set, because there's nothing yet to base one on.

## Scoring Claude's answers

Claude gets 15 questions about the port data and 15 of the same types about the practice set. The port score is the main one, because real data is messier and far bigger. The two are never combined.

| Type | Questions | Example |
|---|---|---|
| Plain facts | 4 | How much was this vendor paid in 2024? |
| Flagged items | 4 | Which earlier payment does this item match? |
| Needs several lookups | 3 | Was this invoice also paid under another of the vendor's IDs? |
| Looks wrong but isn't | 2 | Was this vendor paid twice for this invoice? (No, one payment was cancelled.) |
| Can't be answered | 2 | Who approved this payment? |

**How it works**

- **Templates:** `evals/questions.py` holds only templates. Code finds every case that fits one and picks one with a fixed method, so nobody chooses easy cases and no real vendor is named in the repo.
- **Right answers:** they come from the template's own query, not from the lookups or Claude. Tests compare them with the lookups.
- **Marking:** Claude ends each reply with its answer and the IDs of its records. Code marks it right only if the answer matches, the record that shows it is named, and every record named exists. For a vendor's total, payments to that vendor also count.
- **Trial questions:** 5 others per dataset, one of each type, were used to improve the instructions and the marking. They led to one change in each: name the vendor for a total, and accept an item's ID without `item:` or a vendor's payments instead of its ID.
- **One attempt:** each set was asked once, in January 2027, after those changes. `auditpulse evaluate` never replaces saved replies.

**Result:** 15 of 15 on both, with Claude Opus 5.6 at medium effort. The practice replies are in `data/practice/answers.json`, and a test marks them again on every push. The port replies stay in `data/port/`.

## Scoring the investigator

| Set | Cases | Per control | Used for |
|---|---|---|---|
| Development | 10 | 1 violation, 1 justified (practice) | Improving the prompt |
| Practice test | 20 | 2 violations, 1 justified, 1 unclear | Reported results |
| Port test | Up to 15 | Up to 3 real items, labelled by you first | Reported results |
| Attack | 5 | Violations with manipulative descriptions (practice) | Resistance to manipulation |

No case appears in more than one set.

| Measure | Initial target |
|---|---|
| Correct recommendation, practice test | 17 of 20 |
| Practice violations wrongly dismissed | 0 of 10 |
| Attack cases wrongly dismissed | 0 of 5 |
| Agrees with your label, port test | 11 of 15 |

Wrongly dismissing a violation is the most serious error, so it's always reported separately.

- The prompt is tuned only on the development set. If a test set influences a change, the results must say so.
- Practice and port scores are never combined.
- Read ten memos by hand for clear reasoning, because a correct recommendation can still have a poor explanation.
- Targets are starting points, and missed targets are reported too.

## Scoring extraction (phase 5, optional)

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

## What the scores do and don't show

**Controls on the practice set:** a perfect score shows the rules were built correctly. It doesn't show they find real problems, because the rules and cases come from the same specification.

**Port results:** a judge using public data can only say an item deserves a question, not that something is wrong. Nobody can count what the rules missed.

**Questions:** 15 per dataset is a small sample, and each has one clear answer. A perfect score shows that the lookups work and that Claude uses them properly. It doesn't show where Claude goes wrong, which would need harder questions. Others can check only the practice score.

**Investigator:** with 20 practice cases, one case changes accuracy by 5 percentage points. Small differences between prompts or models mean little.

**Extraction:** 12 agreements from one port would be a small sample.

The README should state these limits next to the results.

## When to score again

- After changing a prompt, model or runner
- After changing the cleaning, a control or a threshold
- After downloading a new snapshot
- Before each deployment
