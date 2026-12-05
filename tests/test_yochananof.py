"""Yochananof's catalogue search."""

import asyncio

from custom_components.basket_compare.yochananof import YochananofCatalog

RAW = {
    "name": "קבנוס פפרוני",
    "sku": "7290000319803",
    "brand": "יחיעם",
    "item_unit": "יח'",
    "stock_status": "IN_STOCK",
    "small_image": {"url": "https://img/x.jpg"},
    "price_range": {"maximum_price": {"final_price": {"value": 14.9}, "regular_price": {"value": 16.9}}},
}


class FakeResponse:
    status = 200

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def json(self):
        return {"data": {"productSearchWithoutFilters": {"products": [RAW]}}}


class FakeSession:
    def post(self, url, json, headers, timeout):
        return FakeResponse()


def test_a_search_result_reads_price_and_barcode():
    [found] = asyncio.run(YochananofCatalog(FakeSession()).search("קבנוס"))
    assert found.price == 14.9 and found.on_sale
    assert found.sku == "7290000319803"


def _product(**kw):
    from custom_components.basket_compare.yochananof import Product

    base = dict(
        sku="7290000347752",
        name="תה",
        brand=None,
        item_unit="יח'",
        price=22.9,
        regular_price=22.9,
        image_url=None,
        in_stock=True,
    )
    return Product(**{**base, **kw})


def test_a_deal_label_reads_as_count_and_total():
    from custom_components.basket_compare.yochananof import parse_deal

    assert parse_deal("2 יח' ב- ‏35 ₪") == (2, 35.0)
    assert parse_deal("3 יח׳ ב-10.90 ₪") == (3, 10.9)
    assert parse_deal("ב- 9.90 ₪") == (1, 9.9)
    assert parse_deal("במבצע 22.90 ₪") == (1, 22.9)
    assert parse_deal("מבצע מועדון") is None


def test_a_multi_buy_counts_for_every_full_set():
    tea = _product(deal="2 יח' ב- 35 ₪")
    assert tea.on_sale
    assert tea.price_for(1) == 22.9
    assert tea.price_for(2) == 35.0
    assert round(tea.price_for(5), 2) == 92.9
    assert tea.to_dict()["deal_count"] == 2 and tea.to_dict()["deal_price"] == 35.0


def test_a_club_only_deal_is_shown_but_not_counted():
    tea = _product(deal="2 יח' ב- 35 ₪", deal_loyalty_only=True)
    assert tea.on_sale
    assert round(tea.price_for(2), 2) == 45.8
    assert tea.to_dict()["deal_price"] is None


def test_a_one_unit_sale_lowers_the_price():
    paste = _product(price=29.9, regular_price=29.9, deal="במבצע 22.90 ₪")
    assert paste.price_for(1) == 22.9
    assert round(paste.price_for(3), 2) == 68.7


def test_a_deal_dearer_than_the_price_is_ignored():
    assert round(_product(deal="2 יח' ב- 50 ₪").price_for(2), 2) == 45.8


def test_the_deal_arrives_from_the_search():
    raw = {**RAW, "discount_details": {"description": "2 יח' ב- ‏35 ₪", "is_loyalty_only": False}}

    class Session(FakeSession):
        def post(self, url, json, headers, timeout):
            assert "discount_details" in json["query"]
            response = FakeResponse()
            response.json = lambda: _async({"data": {"productSearchWithoutFilters": {"products": [raw]}}})
            return response

    [found] = asyncio.run(YochananofCatalog(Session()).search("קבנוס"))
    assert found.deal == "2 יח' ב- 35 ₪"


async def _async(value):
    return value
