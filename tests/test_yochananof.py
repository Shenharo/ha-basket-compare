"""Yochananof's catalogue: prices, and the link to each product's page."""

import asyncio

from custom_components.basket_compare.yochananof import YochananofCatalog

RAW = {
    "name": "קבנוס פפרוני",
    "sku": "7290000000017",
    "brand": "יחיעם",
    "item_unit": "יח'",
    "stock_status": "IN_STOCK",
    "small_image": {"url": "https://img/x.jpg"},
    "price_range": {"maximum_price": {"final_price": {"value": 14.9}, "regular_price": {"value": 16.9}}},
}


class FakeResponse:
    def __init__(self, body):
        self.status = 200
        self._body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def json(self):
        return self._body


class FakeSession:
    """Answers like Magento: an unknown field fails the whole query."""

    def __init__(self, knows_links):
        self.knows_links = knows_links
        self.queries = []

    def post(self, url, json, headers, timeout):
        self.queries.append(json["query"])
        if "url_key" in json["query"]:
            if not self.knows_links:
                return FakeResponse(
                    {"errors": [{"message": 'Cannot query field "url_key" on type "ProductInterface".'}]}
                )
            raw = {**RAW, "url_key": "kabanos-pepperoni", "url_suffix": ".html"}
        else:
            raw = RAW
        return FakeResponse({"data": {"productSearchWithoutFilters": {"products": [raw]}}})


def test_a_product_links_to_its_page():
    [found] = asyncio.run(YochananofCatalog(FakeSession(knows_links=True)).search("קבנוס"))
    assert found.url == "https://yochananof.co.il/kabanos-pepperoni.html"
    assert found.to_dict()["url"] == found.url
    assert "url_key" not in found.to_dict()


def test_without_links_the_prices_still_come():
    session = FakeSession(knows_links=False)
    catalog = YochananofCatalog(session)
    [found] = asyncio.run(catalog.search("קבנוס"))
    assert found.price == 14.9 and found.url is None
    asyncio.run(catalog.search("קבנוס"))
    # Asked once with links, then never again.
    assert sum("url_key" in q for q in session.queries) == 1
