-- Money is in whole cents, in columns ending _cents. Dates are YYYY-MM-DD.
-- system is 'old' or 'new' for the port's own systems, and 'city' for the second city system,
-- which the controls leave out.
-- raw_payments is created from the files' own columns, plus line_id.

CREATE TABLE snapshot (
    snapshot_id TEXT PRIMARY KEY,
    downloaded_at TEXT NOT NULL,
    row_count INTEGER NOT NULL,
    total_cents INTEGER NOT NULL
) STRICT;

CREATE TABLE vendors (
    vendor_key TEXT PRIMARY KEY,
    vendor_ids TEXT NOT NULL, -- JSON list
    names TEXT NOT NULL, -- JSON list
    first_paid_on TEXT NOT NULL
) STRICT;

CREATE TABLE invoices (
    invoice_key TEXT PRIMARY KEY,
    vendor_key TEXT NOT NULL REFERENCES vendors,
    system TEXT NOT NULL,
    invoice_number TEXT NOT NULL,
    number_cleaned TEXT NOT NULL,
    invoice_date TEXT NOT NULL,
    due_date TEXT,
    net_cents INTEGER NOT NULL,
    first_paid_on TEXT NOT NULL
) STRICT;

CREATE TABLE invoice_payments (
    invoice_key TEXT NOT NULL REFERENCES invoices,
    transaction_id TEXT NOT NULL,
    vendor_key TEXT NOT NULL REFERENCES vendors,
    first_paid_on TEXT NOT NULL,
    first_posted_cents INTEGER NOT NULL, -- total of the lines posted on the first day
    net_cents INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('paid', 'cancelled', 'credit')),
    PRIMARY KEY (invoice_key, transaction_id)
) STRICT;

CREATE TABLE purchase_orders (
    po_key TEXT PRIMARY KEY,
    po_num TEXT NOT NULL,
    vendor_key TEXT NOT NULL REFERENCES vendors,
    system TEXT NOT NULL,
    po_date TEXT NOT NULL, -- the earliest, because some orders have several
    first_invoice_date TEXT NOT NULL,
    net_cents INTEGER NOT NULL
) STRICT;

CREATE TABLE payment_lines (
    line_id TEXT PRIMARY KEY,
    vendor_key TEXT NOT NULL REFERENCES vendors,
    invoice_key TEXT NOT NULL REFERENCES invoices,
    po_key TEXT REFERENCES purchase_orders,
    transaction_id TEXT NOT NULL,
    paid_on TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    system TEXT NOT NULL CHECK (system IN ('old', 'new', 'city')),
    description TEXT,
    item_code TEXT,
    unit TEXT,
    unit_price REAL,
    quantity REAL
) STRICT;

CREATE INDEX payment_lines_vendor ON payment_lines (vendor_key, paid_on);
CREATE INDEX payment_lines_invoice ON payment_lines (invoice_key);
CREATE INDEX payment_lines_po ON payment_lines (po_key);
CREATE INDEX invoices_vendor ON invoices (vendor_key, number_cleaned);

CREATE TABLE quality_results (
    check_id TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    issue_count INTEGER NOT NULL,
    population INTEGER NOT NULL,
    blocking INTEGER NOT NULL,
    details TEXT NOT NULL -- JSON list of the records behind the count
) STRICT;

-- The tables below are empty after a build. `auditpulse run` adds to them.

CREATE TABLE runs (
    run_id INTEGER PRIMARY KEY,
    dataset TEXT NOT NULL,
    snapshot_id TEXT NOT NULL REFERENCES snapshot,
    started_at TEXT NOT NULL,
    code_version TEXT NOT NULL -- Git commit, ending in -dirty if files had changed
) STRICT;

CREATE TABLE control_results (
    run_id INTEGER NOT NULL REFERENCES runs,
    control_id TEXT NOT NULL,
    tested INTEGER NOT NULL, -- 0 means the control was not run, not that it passed
    not_testable TEXT NOT NULL, -- JSON object of reasons and counts
    item_count INTEGER NOT NULL,
    limits TEXT NOT NULL, -- JSON object of the numbers and dates in the rule
    PRIMARY KEY (run_id, control_id)
) STRICT;

CREATE TABLE items (
    run_id INTEGER NOT NULL,
    item_id TEXT NOT NULL, -- the same in every run
    control_id TEXT NOT NULL,
    match TEXT NOT NULL, -- which rule of the control, or '' if it has only one
    vendor_key TEXT NOT NULL REFERENCES vendors,
    record_type TEXT NOT NULL,
    record_id TEXT NOT NULL,
    related_ids TEXT NOT NULL, -- JSON list of the earlier records it was compared with
    amount_cents INTEGER NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH')),
    reason TEXT NOT NULL,
    details TEXT NOT NULL, -- JSON object of the facts behind the reason
    PRIMARY KEY (run_id, item_id),
    FOREIGN KEY (run_id, control_id) REFERENCES control_results
) STRICT;
