"""The parser against a real confirmation email (personal details replaced)."""

from datetime import date
from pathlib import Path

from custom_components.basket_compare.order_parser import MAX_ITEMS, is_weighed, parse_number, parse_order_html

FIXTURE = Path(__file__).parent / "fixtures" / "order_confirmation.html"


def _order():
    return parse_order_html(FIXTURE.read_text(encoding="utf-8"))


def test_reads_delivery_and_totals():
    order = _order()
    assert order.order_number == "8509581"
    assert order.delivery_date == date(2026, 3, 17)
    assert order.delivery_window == "19:00–21:00"
    assert order.handling_fee == 29.0
    assert order.total == 1117.0
    assert order.savings == 246.3


def test_lines_add_up_to_the_total_the_email_asks_for():
    order = _order()
    assert len(order.items) == 49
    assert round(order.items_total + order.handling_fee, 2) == order.total


def test_a_deal_keeps_both_prices():
    item = _order().items[0]
    assert item.name == "מרכך כביסה סופר מרוכז אולטרה פרש"
    assert item.manufacturer == "סנו מקסימה"
    assert item.quantity == 2
    assert item.price == 20.0
    assert item.regular_price == 40.2
    assert item.on_sale
    assert item.unit_price == 10.0


def test_a_line_without_a_deal_has_no_regular_price():
    item = _order().items[1]
    assert item.name == "משולש פרמז'נו Zanetti"
    assert item.regular_price is None
    assert not item.on_sale


def test_produce_has_no_manufacturer_and_weighed_lines_are_per_kilo():
    items = {i.name: i for i in _order().items}
    assert items["מלפפון"].manufacturer is None
    assert not items["מלפפון"].weighed
    cherry = items["עגבניות שרי תמר"]
    assert cherry.weighed
    assert cherry.quantity == 1.5
    assert round(cherry.unit_price, 2) == 24.9


def test_an_email_without_a_basket_still_gives_the_delivery():
    html = """<table>
      <tr><td class="heading">תאריך אספקה</td><td class="details">20/03/2026</td></tr>
      <tr><td class="heading">שעת אספקה</td><td class="details">08:00 ל- 10:00</td></tr>
    </table>"""
    order = parse_order_html(html)
    assert order.items == []
    assert order.delivery_date == date(2026, 3, 20)
    assert order.delivery_window == "08:00–10:00"


def test_columns_are_found_by_heading_not_position():
    html = """<table>
      <tr><th>מחיר (בש"ח)</th><th>כמות</th><th>פריט</th><th>מידה</th><th>יצרן</th></tr>
      <tr><td>12.50</td><td>1.00</td><td>חומוס</td><td>יח'</td><td>צבר</td></tr>
    </table>"""
    [item] = parse_order_html(html).items
    assert (item.name, item.manufacturer, item.price, item.quantity) == ("חומוס", "צבר", 12.5, 1)


def test_helpers():
    assert parse_number("1,117.00 ₪") == 1117.0
    assert parse_number("") is None
    assert is_weighed('ק"ג')
    assert is_weighed("ק״ג")
    assert not is_weighed("יח'")


def test_absurd_input_is_bounded():
    assert parse_number("9" * 400) is None
    row = "<tr><td>חומוס</td><td>צבר</td><td>1</td><td>יח'</td><td>5</td></tr>"
    head = "<tr><th>פריט</th><th>יצרן</th><th>כמות</th><th>מידה</th><th>מחיר</th></tr>"
    assert len(parse_order_html(f"<table>{head}{row * (MAX_ITEMS + 50)}</table>").items) == MAX_ITEMS
