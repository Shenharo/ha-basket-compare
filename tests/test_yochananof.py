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
