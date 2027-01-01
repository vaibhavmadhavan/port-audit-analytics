# Architecture

## Principle

Code decides what to flag. Claude reads documents and explains items. A person makes the final decision.

## Data flow

```
 Checkbook L.A. ──► download ──► clean ──► quality checks
                                                │
 practice set ──────────────────────────────────┤
                                                ▼
 agreements ──► extraction [LLM] ──► terms ──► controls ──► items to review
                                                                  │
                          evidence lookups ◄──────────────────────┤
                                  │                               │
                                  └──────► investigator [LLM] ◄───┘
                                                  │
                                                  ▼
                                            checked memos ──► your review ──► dashboard

 answer key ──► scoring (practice set only)
```

The agreements branch is optional (phase 5). Only the steps marked `[LLM]` call Claude. Both save their results, so everything else runs without it.

## One pipeline, two datasets

Every command takes `--dataset practice` or `--dataset port`. Both use the same columns, cleaning, controls and lookups, so the code being scored is the code that runs on real data. Each dataset has its own database file, and they are never mixed.

## Components

| Component | Responsibility | Must not |
|---|---|---|
| `source/` | Download the port data, check totals, record the snapshot | Change values |
| `clean/` | Build the tables and count every correction | Drop anything silently |
| `practice/` | Create the fictional dataset and answer key | Use real vendor names |
| `quality/` | Stop the run when data is incomplete or inconsistent | Fix data |
| `controls/` | Apply the rules and report what was tested | Call an LLM or cut off results |
| `agreements/` (optional) | Match payments to agreements and combine amendments | Guess missing terms |
| `evidence/` | Read-only lookups, plus quote and source checks | Write to payment data |
| `audit_mcp/` | Expose lookups and save tools to Claude Code | Accept raw SQL |
| `llm/` | Prompts, output formats and the runner | Decide what gets flagged |
| `evals/` | Compare results with the answer key and hand labels | Be reachable from an LLM session |
| `dashboard/` | Show results | Show real vendors in public mode |

## Repo layout

This is the finished layout, including the optional phases. Folders are added when their first file is written.

```
port-audit-analytics/
├── README.md, LICENSE
├── pyproject.toml
├── docs/
├── auditpulse/                 installable package
│   ├── cli.py, __main__.py, config.py, build.py, db.py, schema.sql
│   ├── source/checkbook_la.py
│   ├── clean/                  payments.py, vendors.py
│   ├── practice/               payments.py, agreements.py, cases.py
│   ├── quality/checks.py
│   ├── controls/               base.py, runner.py, ct001_duplicates.py, ...
│   ├── agreements/             matching.py, terms.py
│   ├── evidence/               lookups.py, checks.py
│   ├── audit_mcp/server.py
│   ├── llm/                    claude_code.py, prompts/, schemas.py
│   ├── evals/                  score.py, questions.py, evaluate.py
│   └── dashboard/app.py
├── data/
│   ├── practice/               committed: snapshot, answer key, Claude's answers, agreements, memos
│   ├── agreements/             committed: index and extracted terms
│   │   └── files/              ignored: PDFs
│   ├── published/              committed: scores and port totals only
│   └── port/                   ignored: snapshot, database, Claude's answers, memos, reviews, labels
├── tests/
└── .github/workflows/ci.yml
```

## What is public and what stays local

| Item | In the public repo? |
|---|---|
| Code, docs and practice set | Yes |
| Agreement index with links, and extracted terms | Yes. These are facts from public documents, not findings. |
| Agreement PDFs | No. The index links to each source. |
| Port payments | No. The download script fetches them. |
| Port items, including `items.csv`, memos, labels and reviews | **No** |
| Claude's answers about port payments | **No**, because the questions name real vendors |
| Port totals per control, and the number of right answers | Yes, with no vendor details |

## Commands

These are the planned commands. Run `auditpulse --help` to see which ones exist so far. `agreements` and `extract` belong to the optional phase 5.

| Command | What it does |
|---|---|
| `auditpulse demo` | Build, run and score the practice set, offline, and show some of the items |
| `auditpulse download` | Fetch the port data and record a snapshot |
| `auditpulse build` | Clean the data, create the database, run quality checks |
| `auditpulse run` | Run the controls, record a new run and save the ranked items in `items.csv` |
| `auditpulse score` | Compare the latest practice run with the answer key. Fails unless the score is perfect. |
| `auditpulse ask ["QUESTION"]` | Ask Claude about the payments. Without a question, it opens a conversation. Uses the practice set unless you add `--dataset port`. |
| `auditpulse evaluate [--trial]` | Ask Claude the questions with known answers and mark its replies. Saved replies are marked again without calling Claude. |
| `auditpulse serve-mcp` | Start the MCP server. `ask` does this for you. |
| `auditpulse agreements candidates` | List agreements worth collecting |
| `auditpulse agreements add FILE --serial 3726` | Add a document to the index |
| `auditpulse extract [--limit 3]` | Extract terms from documents with no current result |
| `auditpulse investigate ITEM` | Draft a memo |
| `auditpulse review ITEM --decision confirm\|dismiss --note "..."` | Record your decision |
| `auditpulse publish-summary` | Write the port totals for the public dashboard |
| `auditpulse dashboard [--public]` | Open the dashboard |

## Storage

- **The databases are disposable.** `auditpulse build` recreates them from the files in `data/`. Run history lasts until the next build.
- **LLM results, labels and reviews are saved as files**, because they can't be recreated for free.
- **Results expire when their input changes.** An extraction stores its document's hash, and a memo stores a hash of its item. If either no longer matches, the result is marked stale and isn't used.
- **Port results need a backup.** Git ignores them, so they exist only on your machine.

## Running the LLM steps

| | Development | Later, optional |
|---|---|---|
| Runner | Claude Code, started by a script | Claude API |
| Paid for by | Your Claude plan's usage limits | API key |
| Prompts, lookups, checks | Shared | Shared |

## Technology

| Need | Choice | Why |
|---|---|---|
| Language | Python 3.12 or later | The main libraries were checked on the current 3.14 setup |
| Database | SQLite | One user, a few hundred thousand rows, no server |
| Data handling | pandas 3 | Already in use |
| Download | Python's own `urllib`, plus `certifi` | `certifi` supplies the certificates that some Python installs lack |
| Output formats | Pydantic | Describes each lookup's inputs, and will validate memos |
| PDF text | pypdf | Read a 39-page City agreement successfully; scanned files would need OCR |
| MCP | `mcp` 2.x | Version 2 renamed `FastMCP` to `MCPServer`, so older tutorials don't apply |
| Dashboard | Streamlit | Python only, quick to build |
| Tests and linting | pytest, ruff | Standard |

## Decisions

| Decision | Reason | Trade-off |
|---|---|---|
| Use Port of Los Angeles payments | Real port, real vendors, open licence | No approvals, contracts or container billing |
| Build for one data source | Depth on real data shows more than options nobody has tried | Another source would need its own cleaning and limits |
| Keep a separate practice set | Real data has no answer key | Fictional cases are cleaner than real ones |
| Keep port findings local | Public data can't fully explain an item, and descriptions reveal vendors | The public demo shows less |
| Work from a snapshot | The source changes daily | Needs refreshing by hand |
| Detect with rules | Results must be repeatable and explainable | New problems need new rules |
| Combine amendments in code | Claude reads one document at a time, so errors are easier to find | More code |
| Claude can't write SQL | Fixed lookups give checked totals and an ID for every record | It can't answer a question that no lookup covers |
| No RAG | Items link to agreements by number | Revisit if the document set grows |
| One agent | Each item is small enough for one session | Cases run one after another |
| Money stored as whole cents | Avoids rounding errors when matching amounts | Values must be converted for display |
