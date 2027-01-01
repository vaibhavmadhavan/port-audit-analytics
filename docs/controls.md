# Control specifications

Flagged records are called **items to review**. The data can't show that anything improper happened.

## Summary

| Control | Looks for | Items in the snapshot | Value |
|---|---|---|---|
| CT001 | Possible duplicate payments: exact match | 51 | $383,940 |
| CT001 | Possible duplicate payments: similar | 178 | $3.7 million |
| CT001 | Possible duplicate payments: posted twice | 82 | $2.5 million |
| CT002 | Price jumps | 41 | $17,927 |
| CT003 | Purchase orders dated long after the invoice | 409 | $82.6 million |
| CT005 | Large early payments to new vendors | 94 | $104.7 million |
| CT008 | Yearly spending just below the approval limit | 72 | $10.2 million |
| CT006 | Invoices after an agreement ended | Not built | Optional phase 5 |
| CT010 | Spending above an agreement's maximum | Not built | Optional phase 5 |

That is 927 items from the first five controls: 256 high, 467 medium and 204 low. They come from `auditpulse run` on the 31 December 2026 snapshot, without the city system. The value is the amount to look at, not money lost. Don't add the values together, because one payment can be part of several items.

## What every control returns

| Field | Meaning |
|---|---|
| `tested` | Records the rule was applied to |
| `not_testable` | Records skipped because something was missing, with the reason |
| `items` | Every record that met the rule, with no limit on rows. Each has an amount, a severity and one sentence saying why it was flagged. |

Zero items counts as a pass only if `tested` is above zero. Otherwise the control is reported as **not run**.

## Severity

Each control has a base severity of LOW, MEDIUM or HIGH. It goes up one level at $100,000 or more and down one level below $5,000. Items are ranked by severity, then amount.

Two rules always give the same level because of the amounts they look for: every CT005 item is HIGH and every CT008 item is MEDIUM.

## CT001 Possible duplicate payments

- **Risk:** the same work is paid for twice.
- **Exact match:** the same vendor, cleaned invoice number and amount appear in more than one payment, and none of them was cancelled. A cancelled payment is one that nets to zero, because the source's own label is unreliable. **Base severity:** HIGH.
- **Similar:** a vendor has exactly two invoices for the same total of $1,000 or more, with different numbers and dates no more than 7 days apart. **Base severity:** MEDIUM.
- **Posted twice:** one payment ID was posted in full on two dates, so its net is exactly twice its first posting. **Base severity:** MEDIUM, because a reissued check could explain it.
- **Flags:** the later payment or invoice, or the payment that was posted twice. **Amount:** the repeated amount.
- **Boundary:** 7 days apart is flagged and 8 isn't. $1,000.00 is flagged and $999.99 isn't.
- **Why "exactly two":** regular fees repeat many times. Without this rule, the similar match gives about 1,000 items.
- **Near miss:** a payment that was cancelled and issued again, or reversed and posted again.
- **Could be explained by:** separate jobs at the same price, shown in the descriptions, or a check that was reissued.

## CT002 Price jumps

- **Risk:** a vendor raises prices without anyone noticing.
- **Rule:** the unit price is more than 25% above the median of at least 3 earlier purchases of the same item, unit and vendor.
- **Earlier** means paid on an earlier date.
- **Leaves out:** fuel, because its price follows the market. That means any description mentioning fuel, diesel, gasoline or unleaded.
- **Flags:** the payment line. **Amount:** (price − earlier median) × quantity. **Base severity:** LOW.
- **Boundary:** exactly 25% above isn't flagged.
- **Coverage:** only 816 purchases can be tested, because few lines have an item code. Refunds and other negative lines aren't purchases. The value is small, so this is mainly a demonstration.
- **Near miss:** a 20% increase.
- **Could be explained by:** a different specification under the same item code.

## CT003 Purchase order dated long after the invoice

- **Risk:** work was ordered without going through purchasing first.
- **Rule:** the purchase order is dated more than 90 days after its first invoice, and its net payments are above $25,000.
- **Order date:** the earliest, when an order has several.
- **Flags:** the purchase order. **Amount:** its net payments. **Base severity:** MEDIUM.
- **Boundary:** 90 days isn't flagged and 91 is. Exactly $25,000 isn't flagged.
- **Why the limits are high:** about 68% of purchase orders are dated after their first invoice, so that alone is normal here. It suggests orders are often recorded when the invoice arrives.
- **Near miss:** a small order dated 200 days late.
- **Could be explained by:** an order entered again after the system change, or work done under an existing agreement.

## CT005 Large early payments to new vendors

- **Risk:** a vendor receives large sums before a track record exists.
- **Rule:** a vendor first paid on or after 1 July 2018 receives more than $100,000 in total within 30 days of its first payment.
- **Flags:** the vendor. **Amount:** the total paid in that period. **Base severity:** MEDIUM.
- **Boundary:** day 29 counts and day 30 doesn't. Exactly $100,000 isn't flagged.
- **First payment:** the earliest under any ID or name linked to the vendor. Otherwise vendors given new IDs in 2024 would look new.
- **Not testable:** vendors first paid before 1 July 2018, because the data starts in July 2017.
- **Near miss:** an existing vendor with a new ID.
- **Could be explained by:** grants, government bodies, or a renamed company.

## CT006 Invoice after the agreement ended (phase 5, optional)

- **Risk:** work continues without a valid agreement.
- **Rule:** an invoice quoting an agreement is dated more than 60 days after its end date, including amendments.
- **Flags:** the invoice. **Amount:** its net total. **Base severity:** HIGH.
- **Boundary:** 60 days isn't flagged and 61 is.
- **Why 60 days:** vendors bill after the work is done, and the data has no service dates.
- **Not testable:** no agreement quoted, or no known end date.
- **Near miss:** an agreement extended by an amendment.
- **Could be explained by:** a description showing the work was done before the end date.

## CT008 Yearly spending just below the approval limit

- **Risk:** spending is kept just under the level that needs Board approval.
- **Rule:** a vendor's net payments in a calendar year are at least $135,000 and no more than $150,000.
- **Flags:** the vendor and year. **Amount:** the year's total. **Base severity:** LOW.
- **Boundary:** $135,000.00 and $150,000.00 are flagged. One cent less or more isn't. Exactly $150,000 counts because only contracts above it must go to the Board.
- **Not testable:** 2017, because the data starts in July. Of the 7 vendors in the range that year, 4 spent more than $150,000 in 2018.
- **Unfinished year:** the latest year is tested, and its items say when the data ends.
- **Where the limit comes from:** [Administrative Code Section 10.1.1](https://codelibrary.amlegal.com/codes/los_angeles/latest/laac/0-0-0-37925) lets the Board allow the Executive Director to sign contracts of up to $150,000 a year alone. The sources and the date they were checked are in the [plan](plan.md#the-approval-limit-behind-ct008).
- **Limits:** the rule applies to contracts, not vendors, and may not follow the calendar year. Expect many ordinary results.
- **Signal in the data:** 72 vendor-years fall in this band, compared with 66 in the $15,000 below it and 45 in the $15,000 above. That's a small bump, not proof of anything.
- **Near miss:** a yearly total of $150,000.01.
- **Could be explained by:** steady spending at a similar level every year.

## CT010 Spending above an agreement's maximum (phase 5, optional)

- **Risk:** more is spent than the Board approved.
- **Rule:** total net payments quoting an agreement exceed its maximum, using the amendments in force on each payment date.
- **Flags:** the first payment that goes over the maximum. **Amount:** the total excess. **Base severity:** HIGH.
- **Boundary:** spending exactly equal to the maximum isn't flagged.
- **Coverage:** payments that don't quote the number are missed, so the control can miss cases. It can also flag too much if a number is misread, so check each match.
- **Not testable:** no stated maximum, or an agreement that began before July 2017.
- **Shared maximums:** some agreements set one limit for a group of firms. Compare the group's combined spending.
- **Near miss:** an increase approved by an amendment before the payment.
- **Could be explained by:** an amendment that hasn't been collected.

## Retired controls

Retired numbers aren't reused.

| Control | Why it was dropped |
|---|---|
| CT004 Weekend payment | 305 lines on 7 dates, each the third Saturday of a month. This looks like scheduled processing. |
| CT007 Container volume | No billing unit is per container, and only 6 lines mention TEU or containers. The units are mostly items, gallons and lots. |
| CT009 Out-of-scope billing | Agreements describe scope in general language, so a rule can't decide it. |

CT002, CT003, CT005 and CT008 keep their numbers but have new rules, because the data doesn't include contract rates, approvals, registration dates or purchasing limits for single orders.
