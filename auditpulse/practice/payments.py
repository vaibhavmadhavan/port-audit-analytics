"""Fictional vendors and ordinary payments, in the same format as the port's files.

Every vendor, person and payment is invented. No control should flag anything made here: the
planted problems are in cases.py.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from random import Random

from auditpulse.clean.payments import CITY_SOURCE, NEW_SYSTEM_FROM, PORT_SOURCE
from auditpulse.source.checkbook_la import COLUMNS

DEPARTMENT = "FICTIONAL PRACTICE DATA"
FIRST_DAY, LAST_DAY = date(2017, 7, 3), date(2026, 12, 21)
OLD_SYSTEM_ENDS, NEW_SYSTEM_STARTS = date(2024, 9, 17), date.fromisoformat(NEW_SYSTEM_FROM)
NEGATIVES_LABELLED_CANCELLED_FROM = date(2025, 9, 1)
REPOSTING_DAY = date(2025, 4, 30)


@dataclass(frozen=True)
class Vendor:
    name: str
    old_name: str
    old_id: str
    new_id: str
    number_style: str


@dataclass(frozen=True)
class Item:
    code: str
    name: str
    unit: str
    cents: int


@dataclass(frozen=True)
class Line:
    cents: int
    text: str
    item: Item | None = None
    unit_cents: int = 0
    quantity: int = 0


@dataclass(frozen=True)
class Order:
    number: str
    date: date


@dataclass(frozen=True)
class Invoice:
    vendor: Vendor
    number: str
    date: date
    lines: tuple[Line, ...]
    order: Order | None = None

    @property
    def cents(self) -> int:
        return sum(line.cents for line in self.lines)


class Ledger:
    """Writes payments as source rows and hands out realistic, unique numbers.

    Only `Random.random` is used, because Python promises the same sequence from it in every
    version. Each part of the practice set has its own sequence, so adding cases later doesn't
    change the existing rows.
    """

    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []
        self._used: set[str] = set()
        self.start_section("setup")

    def start_section(self, name: str) -> None:
        self._random = Random(f"auditpulse practice set: {name}")

    def chance(self, probability: float) -> bool:
        return self._random.random() < probability

    def between(self, low: int, high: int) -> int:
        return low + int(self._random.random() * (high - low + 1))

    def pick[T](self, options: Sequence[T]) -> T:
        return options[self.between(0, len(options) - 1)]

    def shuffled[T](self, values: Sequence[T]) -> list[T]:
        return sorted(values, key=lambda _: self._random.random())

    def split(self, cents: int, parts: int) -> list[int]:
        """Divide an amount into uneven parts that add up exactly."""
        weights = [self.between(700, 1300) for _ in range(parts)]
        amounts = [cents * weight // sum(weights) for weight in weights]
        amounts[-1] += cents - sum(amounts)
        return amounts

    def unique(self, make: Callable[[], str]) -> str:
        while (value := make()) in self._used:
            pass
        self._used.add(value)
        return value

    def vendor_number(self) -> str:
        return self.unique(lambda: str(self.between(1000, 39999)))

    def vendor(self, name: str, *, old_name: str = "", new_id: bool = False) -> Vendor:
        first = self.vendor_number()
        style = self.pick(["{n}", "00{n}", "{p}-{n}", "INV{n}", "{n}-{y}", "{p}{n}"])
        second = self.vendor_number() if new_id else first
        return Vendor(name, old_name or name, first, second, style)

    def item(self, name: str, unit: str, cents: int) -> Item:
        return Item(self.unique(lambda: f"{self.between(20000, 99999)}.0"), name, unit, cents)

    def invoice(
        self, vendor: Vendor, day: date, lines: Sequence[Line], order: Order | None = None
    ) -> Invoice:
        def number() -> str:
            serial = 1000 + (day - date(2017, 1, 1)).days * 6 + self.between(0, 5)
            return vendor.number_style.format(n=serial, p=vendor.name[:2].upper(), y=f"{day:%y}")

        prefix = f"{vendor.name} "
        unique = self.unique(lambda: prefix + number()).removeprefix(prefix)
        return Invoice(vendor, unique, day, tuple(lines), order)

    def order(self, day: date, paid_on: date) -> Order:
        """Make an order in the numbering of the system that pays it."""
        serial = (day - date(2016, 1, 1)).days * 7
        prefix = "EH" if system(paid_on) == "old" else "PHD"
        return Order(self.unique(lambda: f"{prefix}{10000 + serial + self.between(0, 6):05}"), day)

    def payday(self, day: date, low: int = 12, high: int = 50) -> date:
        """Pick a working day after the invoice, outside the gap between the two systems."""
        paid_on = day + timedelta(self.between(low, high))
        if OLD_SYSTEM_ENDS < paid_on < NEW_SYSTEM_STARTS:
            paid_on = NEW_SYSTEM_STARTS + timedelta(self.between(0, 9))
        return workday(paid_on)

    def pay(self, invoices: Sequence[Invoice], day: date) -> str:
        """Pay invoices in one new payment and return its ID."""
        serial = (day - date(2017, 1, 1)).days * 40

        def number() -> str:
            if system(day) == "old":
                return f"{600000 + serial + self.between(0, 39)}.0"
            if self.chance(0.7):
                return f"3000000{20000000 + serial * 9 + self.between(0, 359)}"
            return str(100000 + serial + self.between(0, 39))

        payment = self.unique(number)
        self.post(invoices, payment, day)
        return payment

    def post(
        self, invoices: Sequence[Invoice], payment: str, day: date, *, reverse: bool = False
    ) -> None:
        """Write every line of the invoices to one payment, or the opposite of them."""
        for invoice in invoices:
            for number, line in enumerate(invoice.lines, 1):
                cents = -line.cents if reverse else line.cents
                self.rows.append(source_row(invoice, number, line, cents, payment, day))

    def settle(self, invoice: Invoice, day: date) -> None:
        """Pay an ordinary invoice, now and then with a reversal, as the port's data shows."""
        payment = self.pay([invoice], day)
        if date(2025, 4, 8) <= day <= date(2025, 4, 18):
            # The pattern behind the port's identical lines of 30 April 2025.
            self.post([invoice], payment, date(2025, 4, 22), reverse=True)
            self.post([invoice], payment, REPOSTING_DAY, reverse=True)
            self.post([invoice], payment, REPOSTING_DAY)
            self.post([invoice], payment, REPOSTING_DAY)
        elif date(2025, 2, 1) <= day <= date(2026, 11, 1) and self.chance(0.06):
            reversed_on = workday(day + timedelta(self.between(0, 9)))
            self.post([invoice], payment, reversed_on, reverse=True)
            self.pay([invoice], self.payday(reversed_on, 3, 20))


def workday(day: date) -> date:
    """Move a weekend date to Monday, because the port doesn't pay on weekends."""
    return day + timedelta(7 - day.weekday()) if day.weekday() > 4 else day


def system(day: date) -> str:
    if OLD_SYSTEM_ENDS < day < NEW_SYSTEM_STARTS or not date(2017, 7, 1) <= day <= LAST_DAY:
        raise ValueError(f"No payments are made on {day}")
    return "old" if day <= OLD_SYSTEM_ENDS else "new"


def vendor_id(vendor: Vendor, day: date) -> str:
    return vendor.old_id if system(day) == "old" else vendor.new_id


def invoice_key(invoice: Invoice, day: date) -> str:
    """The key that the build gives to an invoice paid on this day."""
    return f"{system(day)}:{vendor_id(invoice.vendor, day)}:{invoice.number}"


def money(cents: int) -> str:
    """Write an amount as the source does: 36, 189.6 or 0.07."""
    text = f"{'-' if cents < 0 else ''}{abs(cents) // 100}.{abs(cents) % 100:02}"
    return text.rstrip("0").rstrip(".")


def timestamp(day: date | None) -> str:
    return f"{day}T00:00:00.000" if day else ""


def fiscal_year(day: date) -> str:
    return str(day.year + (day.month >= 7))


def source_row(
    invoice: Invoice, number: int, line: Line, cents: int, payment: str, day: date
) -> dict[str, str]:
    """Fill in the columns that the project reads. The other source columns stay blank."""
    old = system(day) == "old"
    name = invoice.vendor.old_name.upper() if old else invoice.vendor.name
    text = line.text.upper() if old else line.text
    labelled = cents < 0 and day >= NEGATIVES_LABELLED_CANCELLED_FROM
    row = dict.fromkeys(COLUMNS, "") | {
        "fiscal_year": fiscal_year(day),
        "department_name": DEPARTMENT,
        "data_source": PORT_SOURCE,
        "vendor_id": vendor_id(invoice.vendor, day),
        "vendor_name": name,
        "transaction_id": payment,
        "transaction_date": timestamp(day),
        "dollar_amount": money(cents),
        "payment_method": "CHECK" if old else "Check",
        "payment_status": "PAID" if old else "CANCELLED" if labelled else "Paid",
        "inv_num": invoice.number,
        "inv_date": timestamp(invoice.date),
        "invoice_due_date": timestamp(invoice.date + timedelta(30)),
        "inv_line": str(number),
        "inv_dist_line": "1",
        "description": text,
        "detailed_item_description": text,
        "currency": "USD",
    }
    if invoice.order:
        row |= {"po_num": invoice.order.number, "po_date": timestamp(invoice.order.date)}
    if line.item:
        row |= {"item_code": line.item.code, "item_code_name": line.item.name}
        if not old:  # the old system has no unit prices
            row |= {
                "unit_price": money(line.unit_cents),
                "quantity": str(line.quantity),
                "unit_of_measure": line.item.unit,
            }
    return row


@dataclass(frozen=True)
class Vendors:
    """The ordinary vendors, by kind of work. Some planted cases also use them."""

    monthly: dict[str, Vendor]
    parts: dict[str, Vendor]
    projects: dict[str, Vendor]


# Name, work, dollars a month and first month. Fees rise by about 3% every July.
MONTHLY = [
    ("Fennimore Janitorial Services", "Cleaning, administration building", 3150, 2017),
    ("Oakhollow Pest Management", "Pest control, warehouses 3 to 9", 465, 2017),
    ("Brindlewick Waste Haulers", "Waste collection, berths 40 to 60", 6120, 2017),
    ("Calloway & Finch Alarms", "Alarm monitoring", 890, 2017),
    ("Tallowmere Grounds Care", "Grounds maintenance", 4275, 2017),
    ("Starlingford Data Hosting", "Server hosting", 1940, 2020),
    ("Copperquill Elevator Service", "Elevator maintenance", 1385, 2017),
    ("Wrenhaven Water Treatment", "Cooling tower water treatment", 720, 2021),
]

# Name, then what they sell: item, unit and price in cents.
PARTS = {
    "Quillmere Rope & Rigging": [
        ("Mooring line, 2 inch, per foot", "EA", 895),
        ("Shackle, 1 inch galvanized", "EA", 2840),
        ("Wire rope sling, 10 foot", "EA", 11650),
        ("Turnbuckle, jaw and jaw", "EA", 4275),
    ],
    "Bexworth Tidal Electric": [
        ("Contactor, 3 pole 40 amp", "EA", 9480),
        ("Circuit breaker, 100 amp", "EA", 21450),
        ("LED floodlight, 200 watt", "EA", 18720),
        ("Cable, 4 conductor, per roll", "RL", 32500),
    ],
    "Halvorpike Fasteners": [
        ("Hex bolt, 3/4 inch, box of 25", "BX", 3860),
        ("Anchor bolt, epoxy", "EA", 1475),
        ("Lock washer, box of 100", "BX", 1290),
    ],
    "Dunmarrow Marine Paint": [
        ("Epoxy primer, 5 gallon pail", "EA", 24800),
        ("Traffic paint, yellow", "EA", 9650),
        ("Roller cover, 9 inch, pack", "PK", 2130),
    ],
    "Tetherby Pump & Valve": [
        ("Gate valve, 4 inch", "EA", 41200),
        ("Pump seal kit", "EA", 15875),
        ("Check valve, 2 inch", "EA", 8840),
        ("Gasket sheet, neoprene", "EA", 3695),
    ],
    "Larkmoor Safety Supply": [
        ("Hard hat, vented", "EA", 2475),
        ("Work gloves, cut resistant", "PR", 1180),
        ("Safety vest, class 2", "EA", 1565),
        ("First aid refill kit", "EA", 6420),
    ],
    "Ostravale Tool Works": [
        ("Impact socket set", "EA", 17850),
        ("Grinding disc, pack of 10", "PK", 3425),
        ("Drill bit, cobalt, 1/2 inch", "EA", 2690),
    ],
}

PROJECTS = {
    "Greyhollow Bay Dredging": "Dredging, main channel",
    "Ironquay Structural Engineers": "Wharf inspection and design",
    "Pellwick Crane Maintenance": "Crane overhaul program",
    "Sablecrest Environmental": "Sediment sampling and reporting",
    "Marrowfield Paving": "Terminal road resurfacing",
    "Tidewick Fendering Systems": "Fender replacement, berths 90 to 93",
    "Northlight Wharf Electric": "Shore power installation",
}

NEW_IDS = {
    "Fennimore Janitorial Services",
    "Halvorpike Fasteners",
    "Tetherby Pump & Valve",
    "Ironquay Structural Engineers",
}
RENAMED = {"Dunmarrow Marine Paint": "Dunmarrow Coatings"}


def add_ordinary_payments(ledger: Ledger) -> Vendors:
    def vendor(name: str) -> Vendor:
        return ledger.vendor(name, old_name=RENAMED.get(name, ""), new_id=name in NEW_IDS)

    ledger.start_section("ordinary vendors")
    vendors = Vendors(
        monthly={name: vendor(name) for name, *_ in MONTHLY},
        parts={name: vendor(name) for name in PARTS},
        projects={name: vendor(name) for name in PROJECTS},
    )
    for name, text, dollars, first_year in MONTHLY:
        ledger.start_section(name)
        add_monthly_fees(ledger, vendors.monthly[name], text, dollars, first_year)
    for name, goods in PARTS.items():
        ledger.start_section(name)
        items = [ledger.item(*item) for item in goods]
        add_parts(ledger, vendors.parts[name], items, date(2017, 7, 5))
    for name, text in PROJECTS.items():
        ledger.start_section(name)
        add_project(ledger, vendors.projects[name], text)

    ledger.start_section("similar name")
    # A new vendor with a name close to an older one. The build lists it without linking it.
    holdings = ledger.vendor("Quillmere Rope & Rigging Holdings")
    items = [ledger.item("Chain hoist, 1 ton", "EA", 26900)]
    add_parts(ledger, holdings, items, date(2025, 3, 3))

    ledger.start_section("city and empty lines")
    add_city_lines(ledger)
    for _ in range(2):
        ledger.rows.append(
            dict.fromkeys(COLUMNS, "") | {"fiscal_year": "2024", "department_name": DEPARTMENT}
        )
    return vendors


def add_monthly_fees(
    ledger: Ledger, vendor: Vendor, text: str, dollars: int, first_year: int
) -> None:
    for month in range((2027 - first_year) * 12 - 6):
        year, number = divmod(first_year * 12 + 6 + month, 12)
        day = date(year, number + 1, ledger.between(1, 5))
        cents = round(dollars * 1.03 ** (month // 12)) * 100
        paid_on = ledger.payday(day)
        if paid_on <= LAST_DAY:
            line = Line(cents, f"{text}, {day:%B %Y}")
            ledger.settle(ledger.invoice(vendor, day, [line]), paid_on)


def add_parts(ledger: Ledger, vendor: Vendor, items: Sequence[Item], first: date) -> None:
    day = first
    while (paid_on := ledger.payday(day)) <= LAST_DAY:
        lines = []
        for item in ledger.shuffled(items)[: ledger.between(1, 3)]:
            # Prices rise by 2% a year and move by up to 4% either way.
            years = (day - FIRST_DAY).days / 365
            unit_cents = round(item.cents * (1 + 0.02 * years) * ledger.between(96, 104) / 100)
            quantity = ledger.between(1, 12)
            lines.append(Line(unit_cents * quantity, item.name, item, unit_cents, quantity))
        order = None
        if ledger.chance(0.7):
            # Many of the port's orders are recorded shortly after the invoice arrives.
            order = ledger.order(day + timedelta(ledger.between(-25, 11)), paid_on)
        ledger.settle(ledger.invoice(vendor, day, lines, order), paid_on)

        if ledger.chance(0.02):
            credit = Line(-ledger.between(2000, 40000), "Credit for returned goods")
            returned = ledger.invoice(vendor, day + timedelta(9), [credit])
            if (credited_on := ledger.payday(returned.date)) <= LAST_DAY:
                ledger.pay([returned], credited_on)
        day += timedelta(ledger.between(25, 65))


def add_project(ledger: Ledger, vendor: Vendor, text: str) -> None:
    day, order, number = FIRST_DAY, None, 0
    order_paid_on = FIRST_DAY
    while (paid_on := ledger.payday(day)) <= LAST_DAY:
        if number % 3 == 0 or paid_on >= NEW_SYSTEM_STARTS > order_paid_on:
            ordered = day + timedelta(ledger.between(-40, 30))
            order = ledger.order(min(ordered, paid_on - timedelta(1)), paid_on)
        order_paid_on = paid_on
        number += 1
        cents = ledger.between(2800000, 7800000)
        lines = [Line(cents, f"{text}, progress payment {number}")]
        if system(paid_on) == "new" and ledger.chance(0.4):
            lines.append(Line(-cents // 20, "Retention held, 5%"))
        ledger.settle(ledger.invoice(vendor, day, lines, order), paid_on)
        day += timedelta(ledger.between(28, 58))


def add_city_lines(ledger: Ledger) -> None:
    """Payments from the second city system, which the controls leave out."""
    trust = replace(ledger.vendor("Harborside Workers Benefit Trust"), number_style="88000{n}00")
    day = date(2017, 8, 1)
    while (paid_on := ledger.payday(day)) <= LAST_DAY:
        line = Line(ledger.between(400000, 1900000), "Benefit contributions")
        ledger.pay([ledger.invoice(trust, day, [line])], paid_on)
        ledger.rows[-1]["data_source"] = CITY_SOURCE
        day += timedelta(110)
