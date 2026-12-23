"""Read a Hatzi Hinam order out of its confirmation email.

Hatzi Hinam sends the same HTML template for a new order ("אישור הזמנה") and for every
edit of it ("אישור עריכת הזמנה"), and both carry the whole basket as it now stands. That
email is the one record of the order that needs no login: the shop's own API sits behind
a CAPTCHA and a 48-hour token, so reading the mailbox is what lets this run unattended.

Nothing here imports Home Assistant, so the parser is tested against a real email alone.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from html.parser import HTMLParser
import re
from typing import Any

# Column headings of the item table, as the email prints them.
_COL_NAME = "פריט"
_COL_MANUFACTURER = "יצרן"
_COL_QUANTITY = "כמות"
_COL_UNIT = "מידה"
_COL_PRICE = "מחיר"

_LABEL_ORDER_NUMBER = "מספר הזמנה"
_LABEL_DELIVERY_DATE = "תאריך אספקה"
_LABEL_DELIVERY_TIME = "שעת אספקה"
_LABEL_HANDLING_FEE = "דמי טיפול"
_LABEL_TOTAL = 'סה"כ לתשלום'
_LABEL_SAVINGS = "החיסכון שלך"

# Far above any real basket. An email is outside input: without limits, one with thousands
# of lines means thousands of searches, and an absurd number breaks the arithmetic.
MAX_ITEMS = 500
_MAX_NUMBER = 1_000_000

_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def parse_number(text: str | None) -> float | None:
    """Return the first number in text ("1,117.00 ₪" -> 1117.0), or None."""
    if not text:
        return None
    match = _NUMBER_RE.search(text)
    if not match:
        return None
    number = float(match.group(0).replace(",", ""))
    return number if number <= _MAX_NUMBER else None


def is_weighed(unit: str | None) -> bool:
    """Whether a unit label means the price is per kilogram."""
    if not unit:
        return False
    compact = re.sub(r"[\s\"'׳״.]", "", unit)
    return compact in {"קג", "קילו", "קילוגרם", "kg"}


@dataclass
class OrderItem:
    """One line of the basket.

    `price` is what this line costs, after any Hatzi Hinam deal, for the whole quantity;
    `regular_price` is the same line before the deal, present only when there was one.
    """

    name: str
    manufacturer: str | None
    quantity: float
    unit: str
    price: float
    regular_price: float | None = None
    # Not in the email: filled in from Hatzi Hinam's published files when they could be read.
    barcode: str | None = None
    deal: dict[str, Any] | None = None

    @property
    def weighed(self) -> bool:
        return is_weighed(self.unit)

    @property
    def unit_price(self) -> float:
        """Price per unit (or per kilogram), after the deal."""
        return self.price / self.quantity if self.quantity else self.price

    @property
    def on_sale(self) -> bool:
        return self.regular_price is not None and self.regular_price > self.price

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "unit_price": round(self.unit_price, 2), "on_sale": self.on_sale}


@dataclass
class Order:
    """A basket as the latest email describes it."""

    items: list[OrderItem] = field(default_factory=list)
    order_number: str | None = None
    delivery_date: date | None = None
    delivery_window: str | None = None
    handling_fee: float | None = None
    total: float | None = None
    savings: float | None = None
    email_subject: str | None = None
    email_received: datetime | None = None
    email_message_id: str | None = None
    # A later order email was refused because the shop could not be confirmed as its sender.
    newer_unverified: bool = False

    @property
    def items_total(self) -> float:
        return round(sum(item.price for item in self.items), 2)


@dataclass
class _Cell:
    text: str = ""
    struck: str = ""
    header: bool = False


class _TableRows(HTMLParser):
    """Flatten every <tr> in the document into a list of cells.

    The template nests tables and leaves some tags unclosed, so rows are collected flat
    rather than as a tree: each row is just the cells between its <tr> and the next row.
    Struck-through text (the price before a deal) is kept apart from the rest of a cell.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[_Cell]] = []
        self._row: list[_Cell] | None = None
        self._cell: _Cell | None = None
        self._struck_depth = 0
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("style", "script", "head"):
            self._skip_depth += 1
        elif tag == "tr":
            self._close_row()
            self._row = []
        elif tag in ("td", "th"):
            self._close_cell()
            if self._row is None:
                self._row = []
            self._cell = _Cell(header=tag == "th")
        elif tag in ("s", "strike", "del"):
            self._struck_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in ("style", "script", "head"):
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag in ("td", "th"):
            self._close_cell()
        elif tag == "tr":
            self._close_row()
        elif tag in ("s", "strike", "del"):
            self._struck_depth = max(0, self._struck_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._skip_depth or self._cell is None:
            return
        if self._struck_depth:
            self._cell.struck += data
        else:
            self._cell.text += data

    def close(self) -> None:
        super().close()
        self._close_row()

    def _close_cell(self) -> None:
        if self._cell is not None and self._row is not None:
            self._cell.text = " ".join(self._cell.text.split())
            self._cell.struck = " ".join(self._cell.struck.split())
            self._row.append(self._cell)
        self._cell = None

    def _close_row(self) -> None:
        self._close_cell()
        if self._row:
            self.rows.append(self._row)
        self._row = None


def _parse_date(text: str) -> date | None:
    try:
        return datetime.strptime(text.strip(), "%d/%m/%Y").date()
    except ValueError:
        return None


def _parse_window(text: str) -> str:
    """'19:00 ל- 21:00' -> '19:00–21:00'."""
    times = re.findall(r"\d{1,2}:\d{2}", text)
    return "–".join(times) if times else text.strip()


def parse_order_html(html: str) -> Order:
    """Parse the HTML body of an order email. An email without items yields no items."""
    parser = _TableRows()
    parser.feed(html)
    parser.close()

    order = Order()
    columns: dict[str, int] | None = None

    for row in parser.rows:
        texts = [cell.text for cell in row]

        if any(cell.header for cell in row) and any(t == _COL_NAME for t in texts):
            # Headings are matched by name, not position, so a reordered column still
            # lands in the right field.
            columns = {}
            for idx, text in enumerate(texts):
                for key in (_COL_NAME, _COL_MANUFACTURER, _COL_QUANTITY, _COL_UNIT):
                    if text == key:
                        columns[key] = idx
                if text.startswith(_COL_PRICE):
                    columns[_COL_PRICE] = idx
            continue

        if columns is not None and len(columns) == 5 and len(row) > max(columns.values()):
            item = _item_from_row(row, columns)
            if item is not None:
                if len(order.items) < MAX_ITEMS:
                    order.items.append(item)
                continue

        _read_labelled_value(order, texts)

    return order


def _item_from_row(row: list[_Cell], columns: dict[str, int]) -> OrderItem | None:
    name = row[columns[_COL_NAME]].text
    quantity = parse_number(row[columns[_COL_QUANTITY]].text)
    price_cell = row[columns[_COL_PRICE]]
    price = parse_number(price_cell.text)
    if not name or quantity is None or price is None:
        return None
    return OrderItem(
        name=name,
        manufacturer=row[columns[_COL_MANUFACTURER]].text or None,
        quantity=quantity,
        unit=row[columns[_COL_UNIT]].text,
        price=price,
        regular_price=parse_number(price_cell.struck),
    )


def _read_labelled_value(order: Order, texts: list[str]) -> None:
    """Pick up 'label | value' rows: the delivery details above, the totals below."""
    for idx, text in enumerate(texts[:-1]):
        value = texts[idx + 1]
        if text == _LABEL_ORDER_NUMBER:
            order.order_number = value.strip() or None
        elif text == _LABEL_DELIVERY_DATE:
            order.delivery_date = _parse_date(value)
        elif text == _LABEL_DELIVERY_TIME:
            order.delivery_window = _parse_window(value)
        elif text == _LABEL_HANDLING_FEE:
            order.handling_fee = parse_number(value)
        elif text == _LABEL_TOTAL:
            order.total = parse_number(value)
        elif text == _LABEL_SAVINGS:
            order.savings = parse_number(value)
