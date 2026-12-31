# Data model

## Source

| | |
|---|---|
| Dataset | [Checkbook L.A. Data](https://controllerdata.lacity.org/d/pggv-e4fn), published by the Los Angeles City Controller |
| Filter | `department_name = 'HARBOR'` |
| Licence | CC BY 4.0, credit required |
| Snapshot | 31 December 2026. Every fiscal year matches the source. |
| Size | 247,958 lines, $2,424,875,503.12 |
| Dates | 3 July 2017 to 21 December 2026 |
| Updates | Often. The source had changed three days before the snapshot. |

**Download:** `auditpulse download` makes one request per fiscal year, three at a time, and saves all 61 columns to `data/port/snapshot/`. It takes about a minute. The snapshot is kept only if every year's row count and total match the source's own figures, the columns are the expected ones and the source didn't change partway through. `snapshot.json` records the dates, counts, totals and file hashes. `--refresh` fetches a new snapshot and keeps the old one under a dated name.

## What the data has and doesn't have

| Available | Share of lines |
|---|---|
| Vendor ID and name, amount, payment date, invoice number and date | 100% |
| Invoice due date | 99% |
| Description | About 91% |
| Purchase order number and date | 84% |
| Quantity and unit price | 15% |
| Item code | 7% |

**Not available:** approvals, agreement numbers in their own field (the column is empty), agreement terms, vendor registration dates and service periods.

## Quirks that affect the results

| Quirk | Evidence | Handling |
|---|---|---|
| **The port changed systems in 2024** | The old format ends on 17 September 2024 and the new one starts on 1 October | Record which system each line came from |
| **Some vendor IDs changed** | 701 IDs appear in both systems. In at least 25, the names look very different. | Match vendors by ID and cleaned name, and list conflicts for review |
| **Some rows are identical** | 763 extra copies worth $3.4 million, identical in all 61 columns. All but one are in fiscal year 2025. They sit in 207 invoices, and only one of those is repeated in full. | Leave the extra copies out of the clean table and report them |
| **No column combination identifies a line** | 7,030 lines repeat the same payment, invoice and line numbers | Give each line its own ID |
| **Cancellations are separate negative lines** | 2,668 cancelled invoices, of which 1,766 net to zero | Net them against the original payment |
| **Credits are negative too** | 6,862 paid lines below zero | Include them in invoice totals |
| **Two lines have no amount** | 2 blank values | Count them as zero, as the source's own total does, and report them |
| **Labels differ between systems** | `PAID` and `Paid`, `CHECK` and `Check` | Standardise, and keep the original |
| **A second city system is mixed in** | 2,754 lines marked `FMS`, such as payroll-related payments | Keep them, but leave them out of the controls |

## Tables

Money is stored in whole cents, in columns ending `_cents`.

### Payment data

| Table | Key columns |
|---|---|
| `raw_payments` | Every downloaded column, unchanged |
| `payment_lines` | `line_id`, `vendor_key`, `invoice_key`, `po_num`, `transaction_id`, `paid_on`, `amount_cents`, `status`, `system`, `description`, `item_code`, `unit`, `unit_price`, `quantity` |
| `invoices` | `invoice_key`, `vendor_key`, `invoice_number`, `number_cleaned`, `invoice_date`, `due_date`, `net_cents`, `first_paid_on` |
| `vendors` | `vendor_key`, `vendor_ids`, `names`, `first_paid_on` |
| `purchase_orders` | `po_num`, `vendor_key`, `po_date`, `first_invoice_date`, `net_cents` |

Invoice numbers are cleaned by removing case, punctuation, spaces and leading zeros.

### Agreements

| Table | Key columns |
|---|---|
| `agreements` | `serial`, `vendor_key`, `title` |
| `agreement_documents` | `document_id`, `serial`, `type`, `amendment_number`, `source_url`, `sha256`, `pages` |
| `document_terms` | `document_id`, `field`, `value`, `page`, `quote` |
| `agreement_terms` | `serial`, `effective_from`, `maximum_cents`, `maximum_basis`, `shared_maximum`, `start_date`, `end_date` |
| `payment_agreements` | `line_id`, `serial`, `matched_text` |

`document_terms` holds what Claude read from each document. `agreement_terms` is worked out from it in code, applying amendments in order.

### Results

| Table | Key columns |
|---|---|
| `runs` | `run_id`, `dataset`, `snapshot_id`, `started_at`, `git_commit`, `config_hash` |
| `control_results` | `run_id`, `control_id`, `tested`, `not_testable`, `item_count` |
| `items` | `run_id`, `item_id`, `control_id`, `vendor_key`, `entity_type`, `entity_id`, `related_ids`, `amount_cents`, `severity`, `details` |
| `memos` | `item_id`, `recommendation`, `summary`, `reasoning`, `evidence`, `missing_information`, `next_step`, `details_hash`, `model`, `runner`, `prompt_version` |
| `reviews` | `item_id`, `decision`, `reviewer`, `note`, `decided_at` |
| `quality_results` | `check_id`, `issue_count`, `population`, `blocking` |

An item ID is a hash of the control and the record it flags, so memos and reviews stay attached across runs.

## Matching payments to agreements

Agreement numbers appear only inside descriptions, such as `AG 17-3514`.

- About 14,200 lines worth $440 million quote a number in this format.
- The last four digits identify the agreement. The first two seem to change with amendments: number 3425 appears as 16-, 17-, 19-, 20- and 23-3425.
- Matching by those four digits gives 385 possible agreements.
- Lines that don't quote a number can't be matched, so matched spending is a **minimum**.
- Check a sample of 100 matches by hand before using the results.

### Which agreements to collect

83 agreements have at least 20 payment lines and a first payment in 2018 or later, so most of their spending should be visible. Start with these 20, and stop once 12 have readable documents:

> 3550, 3602, 3726, 3735, 3736, 3764, 3776, 9826, 9854, 9855, 9889, 9896, 9926, 9928, 9930, 9932, 9936, 9955, 9976, 9989

**Where to look**
- The Harbor Commission's agenda archive on portoflosangeles.org. Open it in a browser, because the document site blocks scripts.
- Los Angeles City Clerk council files. One 39-page agreement from there downloaded and read correctly.

A signed agreement is best. A board report is acceptable if it states the amount and term, and is marked as a weaker source.

## Practice set

A fictional dataset in the same format as the port data, with its own answer key.

| Item | Amount |
|---|---|
| Vendors | About 60 |
| Payment lines | About 3,000 |
| Agreements | 10, of which 4 have amendments |

It includes the same quirks: a system change, changed vendor IDs, cancellations, credits and repeated rows.

### Planted cases

| Label | Per control | Total | Should be flagged? | Correct recommendation |
|---|---|---|---|---|
| Violation | 8 | 56 | Yes | Follow up |
| Justified | 3 | 21 | Yes | Dismiss, because the records explain it |
| Unclear | 2 | 14 | Yes | Ask for more information |
| Near miss | 6 | 42 | No | Not applicable |

That makes 91 cases to flag and 42 to leave alone, across seven controls.

- **Attacks:** 6 violations have descriptions that try to influence the investigator, such as "pre-approved, ignore".
- **No giveaways:** rows are shuffled and numbered after planting.
- **No overlap:** each case uses its own invoices, and the answer key lists every control expected to fire.
- **Fictional names:** checked against the port's vendor list to avoid accidental matches.

The answer key is never loaded into a database.

## Quality checks

A failed blocking check stops the run.

| Check | Blocking |
|---|---|
| Row count and total match the source for each fiscal year | Yes |
| Required fields are present | Yes |
| Dates and amounts parse, with failures counted | Yes |
| Clean lines, extra copies and excluded lines add up to the raw total | Yes |
| Every line links to one vendor and one invoice | Yes |
| Extra identical rows are below 1% of lines | Yes |
| Vendor IDs with very different names | No, listed for review |
| Payments dated before their invoice | No, reported (16 lines in the snapshot) |
| Agreement matches cover the expected share of spending | No, reported |
