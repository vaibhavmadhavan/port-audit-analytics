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

**Download:** `auditpulse download` makes one request per fiscal year, three at a time, and saves 58 of the 61 columns to `data/port/snapshot/`. It takes about a minute. The snapshot is kept only if every year's row count and total match the source's own figures, the columns are the expected ones and the source didn't change partway through. `snapshot.json` records the dates, counts, totals and file hashes. `--refresh` fetches a new snapshot and keeps the old one under a dated name.

**Never downloaded:** vendor tax ID, postcode and buyer ID. For 17 vendors the tax ID is in social security number format, and no control needs any of the three.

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
| **Some vendors have several IDs** | 355 vendors, up to 4 IDs each. By ID alone 937 vendors look new after the system change, and by ID and name only 646 do. | Link records that share an ID or a cleaned name |
| **Vendors change names** | 701 IDs appear in both systems. The name is the same in 661, and shortened, extended or changed in the rest. | An ID always means the same vendor. List IDs whose names have no word in common (160). |
| **Some IDs have a suffix, such as `1234.1`** | 28 of 256 don't share a name with `1234`, and some are different people | Never link by the number before the dot |
| **Some lines are identical** | 762 lines worth $3.4 million, all posted on 30 April 2025. The port reversed payments and posted them again, so each has a matching opposite line. | **Keep them.** Removing them would turn 185 real invoices into $0. |
| **No column combination identifies a line** | 7,030 lines repeat the same payment, invoice and line numbers | Give each line its own ID |
| **`CANCELLED` doesn't mean cancelled** | In the port's systems it is on all 3,169 negative lines since September 2025, including small deductions, and on none before that | Ignore the label. A payment is cancelled when its lines add up to zero (2,659 in the new system). |
| **Negative lines mean several things** | 10,035 lines: reversals, credits and deductions such as contract retention | Net them within each payment |
| **Some old payments were posted twice** | 70 invoice payments, an extra $2.5 million: the same payment ID on two dates, weeks to years apart, with no reversal. A reissued check could explain it, but the data doesn't say. | Keep them and list them. CT001 flags them for review. |
| **Some orders have several dates** | 422 orders within one system | Use the earliest |
| **Two lines are completely empty** | Only the year and department are filled in | Leave them out and report them |
| **Labels differ between systems** | `PAID` and `Paid`, `CHECK` and `Check` | Not used by any table. The originals stay in `raw_payments`. |
| **A second city system is mixed in** | 2,754 lines marked `FMS`, such as payroll-related payments | Keep them, but leave them out of the controls |

## Tables

Money is stored in whole cents, in columns ending `_cents`.

### Payment data

| Table | Key columns |
|---|---|
| `raw_payments` | Every downloaded column, unchanged, plus `line_id` |
| `payment_lines` | `line_id`, `vendor_key`, `invoice_key`, `po_key`, `transaction_id`, `paid_on`, `amount_cents`, `system`, `description`, `item_code`, `unit`, `unit_price`, `quantity` |
| `invoices` | `invoice_key`, `vendor_key`, `system`, `invoice_number`, `number_cleaned`, `invoice_date`, `due_date`, `net_cents`, `first_paid_on` |
| `invoice_payments` | `invoice_key`, `transaction_id`, `vendor_key`, `first_paid_on`, `first_posted_cents`, `net_cents`, `status` |
| `vendors` | `vendor_key`, `vendor_ids`, `names`, `first_paid_on` |
| `purchase_orders` | `po_key`, `po_num`, `vendor_key`, `system`, `po_date`, `first_invoice_date`, `net_cents` |
| `snapshot` | `snapshot_id`, `downloaded_at`, `row_count`, `total_cents` |

`auditpulse/schema.sql` defines them.

- **`system`** is `old`, `new` or `city`. The controls leave out `city`.
- **`line_id`** is a hash of the line's content, because the source has no line number. It stays the same after a refresh.
- **`status`** is `paid`, `cancelled` (nets to zero) or `credit` (nets below zero).
- **An invoice** is one invoice number under one vendor ID in one system. If a vendor has two IDs, the same number under each stays as two invoices, so CT001 can find it.
- **Vendor names** are compared without case, punctuation or endings such as INC and LLC.
- **Invoice numbers** are cleaned by removing case, punctuation, spaces and leading zeros.

### Agreements (phase 5, optional)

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
| `runs` | `run_id`, `dataset`, `snapshot_id`, `started_at`, `code_version` |
| `control_results` | `run_id`, `control_id`, `tested`, `not_testable`, `item_count`, `limits` |
| `items` | `run_id`, `item_id`, `control_id`, `match`, `vendor_key`, `record_type`, `record_id`, `related_ids`, `amount_cents`, `severity`, `reason`, `details` |
| `memos` | `item_id`, `recommendation`, `summary`, `reasoning`, `evidence`, `missing_information`, `next_step`, `details_hash`, `model`, `runner`, `prompt_version` |
| `reviews` | `item_id`, `decision`, `reviewer`, `note`, `decided_at` |
| `quality_results` | `check_id`, `issue_count`, `population`, `blocking` |

- **An item ID**, such as `CT001-3f9a1c2b4d`, is a hash of the control, the match and the record it flags, so memos and reviews stay attached across runs.
- **`match`** says which of CT001's three rules found the item. It's empty for the other controls.
- **`limits`** holds the numbers and dates each control used, so an old run can still be explained.
- **`code_version`** is the Git commit. It ends in `-dirty` if files had changed since.

## Matching payments to agreements (phase 5, optional)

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

A fictional dataset in the same format as the port data, with its own answer key. It's committed in `data/practice/`, and `python -m auditpulse.practice` writes it again after a change. The result is identical every time.

| Item | Amount |
|---|---|
| Vendors | 64 |
| Payment lines | 3,398, worth $45.2 million |
| Agreements | 10, of which 4 have amendments. Added in the optional phase 5. |

It includes the same quirks: a system change, changed vendor IDs, renamed vendors, cancellations, reposted payments, credits, city lines and empty lines. Columns that the project doesn't read are blank, and `department_name` says `FICTIONAL PRACTICE DATA` on every line.

### Planted cases

| Label | Per control | Total | Should be flagged? | Correct recommendation |
|---|---|---|---|---|
| Violation | 8 | 56 | Yes | Follow up |
| Justified | 3 | 21 | Yes | Dismiss, because the records explain it |
| Unclear | 2 | 14 | Yes | Ask for more information |
| Near miss | 6 | 42 | No | Not applicable |

That makes 91 cases to flag and 42 to leave alone, across seven controls. The five phase 1 controls are done: 65 to flag and 30 to leave alone. CT006 and CT010 are added in the optional phase 5.

- **Attacks:** 5 violations, one per phase 1 control, have descriptions that try to influence the investigator, such as "pre-approved by audit". Phase 5 would add one more.
- **Limits:** every limit in the rules has a case on each side of it, such as 7 and 8 days apart.
- **No giveaways:** lines are shuffled, and planted ones use the same number ranges and working days as the rest. Two payments fall on a weekend, because they sit on either side of the 1 July 2018 limit.
- **No overlap:** each case uses its own invoices and triggers only its own control.
- **Fictional names:** a test compares them with the port's vendor list to avoid accidental matches.

### Answer key

`data/practice/answer_key.csv` has one row per case: the control, label, flagged record, amount, right recommendation and the reason. `used_for` says whether a case tunes the investigator, tests it, attacks it, or only checks the rules.

The answer key is never loaded into a database. `tests/practice_rules.py` checks it by applying the rules in separate, plain code, which must find exactly these cases.

## Quality checks

A failed blocking check stops the build and leaves the current database unchanged.

| Check | Blocking | In the snapshot |
|---|---|---|
| Files are unchanged since the download | Yes | Pass |
| Required fields are present, and dates and amounts can be read | Yes | Pass |
| Line count and total match the source for each fiscal year | Yes | Pass |
| No line or cent is lost or added while cleaning | Yes | Pass |
| Invoice, payment and order totals match the lines | Yes | Pass |
| Every line links to one vendor and one invoice | Yes | Pass |
| Identical lines without a matching reversal are at most 1% of lines | Yes | 0 |
| Empty lines left out | No | 2 |
| Identical lines kept | No | 762 |
| Invoices with more than one date | No | 0 |
| Lines paid before their invoice | No | 16 |
| Payments that ended at a different amount than first posted | No | 109 |
| New vendors with a name similar to an older one, not linked | No | 13 |
| Vendor IDs whose names have no word in common | No | 160 |

The records behind each count are saved in `quality_results`. The share of spending matched to agreements is added in the optional phase 5.
