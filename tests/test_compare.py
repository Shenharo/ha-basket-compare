"""Comparing a basket line by line, and when splitting it is worth it."""

from custom_components.basket_compare.compare import (
    HAZI_HINAM,
    IGNORED,
    SAME,
    YOCHANANOF,
    ItemMatch,
    compare,
)
from custom_components.basket_compare.matcher import MATCHED, NO_MATCH, UNCERTAIN
from custom_components.basket_compare.order_parser import Order, OrderItem
from custom_components.basket_compare.yochananof import Product


def product(price, regular=None, unit="יח'", sku="7290000000001", name="x"):
    return Product(
        sku=sku,
        name="x",
        brand=None,
        item_unit=unit,
        price=price,
        regular_price=regular,
        image_url=None,
        in_stock=True,
    )


def line(name, price, quantity=1.0, unit="יח'", regular=None):
    return OrderItem(name=name, manufacturer=None, quantity=quantity, unit=unit, price=price, regular_price=regular)


def run(pairs, threshold=30.0):
    order = Order(items=[p[0] for p in pairs])
    return compare(order, [p[1] for p in pairs], threshold)


def test_line_totals_are_compared_for_the_whole_quantity():
    result = run([(line("שמפו", price=25.8, quantity=2), ItemMatch(product(11.9), MATCHED, 0.9))])
    row = result["items"][0]
    assert row["yochananof_price"] == 23.8
    assert row["difference"] == -2.0
    assert row["cheaper"] == YOCHANANOF
    assert result["split_saving"] == 2.0


def test_hatzi_hinams_deal_is_what_yochananof_is_compared_with():
    # The line cost 20.00 after "2 for 20"; Yochananof's 13.90 each is dearer, not cheaper
    # than the 40.20 the line would have cost without the deal.
    row = run([(line("מרכך", price=20.0, quantity=2, regular=40.2), ItemMatch(product(13.9), MATCHED))])["items"][0]
    assert row["cheaper"] == HAZI_HINAM
    assert row["difference"] == 7.8


def test_a_few_agorot_either_way_is_the_same_price():
    row = run([(line("חלב", price=6.9), ItemMatch(product(6.88), MATCHED))])["items"][0]
    assert row["cheaper"] == SAME


def test_units_that_differ_are_not_compared():
    result = run([(line("מלפפון", price=7.67, quantity=10), ItemMatch(product(4.9, unit='ק"ג'), MATCHED))])
    row = result["items"][0]
    assert not row["comparable"]
    assert row["reason"] == "different_units"
    assert result["compared_count"] == 0


def test_weighed_against_weighed_is_per_kilo():
    cherry = line("שרי", price=37.35, quantity=1.5, unit='ק"ג')
    row = run([(cherry, ItemMatch(product(19.9, unit='ק"ג'), MATCHED))])["items"][0]
    assert row["yochananof_price"] == 29.85
    assert row["cheaper"] == YOCHANANOF


def test_split_is_recommended_only_above_the_threshold():
    pairs = [
        (line("a", price=50), ItemMatch(product(30), MATCHED)),
        (line("b", price=10), ItemMatch(product(12), MATCHED)),
    ]
    assert run(pairs, threshold=30)["split_recommended"] is False
    assert run(pairs, threshold=20)["split_recommended"] is True
    result = run(pairs, threshold=20)
    assert result["hazi_hinam_compared_total"] == 60
    assert result["yochananof_compared_total"] == 42
    assert result["cheaper_at_yochananof_count"] == 1
    assert result["cheaper_at_hazi_hinam_count"] == 1


def test_unmatched_ignored_and_uncertain_are_counted_apart():
    result = run(
        [
            (line("a", price=10), ItemMatch(None, NO_MATCH)),
            (line("b", price=10), ItemMatch(None, IGNORED)),
            (line("c", price=10), ItemMatch(product(9, regular=12), UNCERTAIN, 0.5)),
        ]
    )
    assert result["unmatched_count"] == 1
    assert result["uncertain_count"] == 1
    # The uncertain line has a price to show, but stays out of the totals.
    assert result["compared_count"] == 0
    assert result["items"][2]["comparable"] and not result["items"][2]["counted"]
    assert result["yochananof_deals_count"] == 1
    assert [r["reason"] for r in result["items"]] == ["not_found", "ignored", None]


def test_produce_is_per_kilo_whatever_its_unit_says():
    # From a real basket: Yochananof labels cucumbers "יח’" and prices them per kilo,
    # and its produce has a shop code, not a barcode. Ten cucumbers are not 69 shekels.
    cucumber = product(6.9, unit="יח’", sku="695", name="מלפפון")
    result = run([(line("מלפפון", price=7.67, quantity=10), ItemMatch(cucumber, MATCHED))])
    assert result["items"][0]["reason"] == "different_units"
    assert result["compared_count"] == 0


def test_weighed_against_weighed_produce_is_compared():
    cherry = product(22.9, unit="יח’", sku="728", name="עגבניות שרי במשקל")
    row = run([(line("שרי", price=24.9, quantity=1, unit='ק"ג'), ItemMatch(cherry, MATCHED))])["items"][0]
    assert row["counted"]
    assert row["cheaper"] == YOCHANANOF


def test_a_price_far_off_ours_is_another_pack_size():
    # One yogurt drink at 6.10 against Yochananof's 22.50: a multipack, not a dear drink.
    result = run([(line("משקה יוגורט", price=12.2, quantity=2), ItemMatch(product(22.5), MATCHED))])
    row = result["items"][0]
    assert row["match"] == UNCERTAIN
    assert row["reason"] == "price_gap"
    assert not row["counted"]
    assert result["split_saving"] == 0
