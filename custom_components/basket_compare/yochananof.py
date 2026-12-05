"""Yochananof's public product search, for prices only.

The queries and the response shape are the ones the Yochananof integration
(github.com/saarglobin/yochananof_ha) already uses against the same GraphQL endpoint.
Searching the catalogue needs no account, so comparing prices does not need the
Yochananof integration installed; only sending items to its shopping list does, and that
goes through its own `yochananof.add_item` service rather than a copy of its client.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import aiohttp

from .order_parser import is_weighed

GRAPHQL_URL = "https://api.yochananof.co.il/graphql"
SHOP_URL = "https://yochananof.co.il/"

_PRODUCT_FIELDS = """
name
sku
brand
item_unit
stock_status
small_image { url }
price_range {
  maximum_price {
    final_price { value }
    regular_price { value }
  }
}
"""

_QUERY_SEARCH = f"""
query ProductSearchWithoutFilters($search: String!) {{
  productSearchWithoutFilters(search: $search) {{
    products {{ {_PRODUCT_FIELDS} }}
  }}
}}
"""

_QUERY_PRODUCT = f"""
query ProductItem($sku: String!) {{
  product(sku: $sku) {{ {_PRODUCT_FIELDS} }}
}}
"""


class YochananofError(Exception):
    """Yochananof answered with an error, or did not answer."""


@dataclass
class Product:
    """A catalogue product. Prices are per item_unit; the SKU is the barcode."""

    sku: str
    name: str
    brand: str | None
    item_unit: str | None
    price: float | None
    regular_price: float | None
    image_url: str | None
    in_stock: bool

    @property
    def url(self) -> str:
        """The product in Yochananof's shop.

        The shop opens a product as a popup over its home page, addressed by SKU; the
        catalogue's url_key pages answer 404.
        """
        return f"{SHOP_URL}?openPopups=search-product-{self.sku}"

    @property
    def weighed(self) -> bool:
        """Whether the price is per kilogram.

        item_unit cannot be trusted for this: Yochananof labels cucumbers "יח’" and prices
        them per kilogram. Produce gives itself away by its SKU, a short shop code where
        everything packaged has a barcode, or by "במשקל" in the name.
        """
        return is_weighed(self.item_unit) or "במשקל" in self.name or (self.sku.isdigit() and len(self.sku) < 7)

    @property
    def on_sale(self) -> bool:
        return self.price is not None and self.regular_price is not None and self.price < self.regular_price

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "on_sale": self.on_sale, "weighed": self.weighed, "url": self.url}

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Product | None:
        sku = data.get("sku")
        name = data.get("name")
        if not sku or not name:
            return None
        maximum = (data.get("price_range") or {}).get("maximum_price") or {}
        return cls(
            sku=str(sku),
            name=name,
            brand=data.get("brand") or None,
            item_unit=data.get("item_unit") or None,
            price=(maximum.get("final_price") or {}).get("value"),
            regular_price=(maximum.get("regular_price") or {}).get("value"),
            image_url=(data.get("small_image") or {}).get("url"),
            # Unknown counts as in stock: a missing field should not hide a price.
            in_stock=data.get("stock_status") != "OUT_OF_STOCK",
        )


class YochananofCatalog:
    """Search and look up Yochananof products."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session

    async def _graphql(self, query: str, variables: dict[str, Any], operation: str) -> dict[str, Any]:
        headers = {
            "Content-Type": "application/json",
            "Origin": "https://yochananof.co.il",
            "Referer": "https://yochananof.co.il/",
        }
        payload = {"query": query, "variables": variables, "operationName": operation}
        try:
            async with self._session.post(
                GRAPHQL_URL,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                if resp.status >= 400:
                    raise YochananofError(f"HTTP {resp.status} from Yochananof")
                body = await resp.json()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise YochananofError(f"Could not reach Yochananof: {err}") from err
        except ValueError as err:
            raise YochananofError(f"Yochananof sent something that is not JSON: {err}") from err

        if errors := body.get("errors"):
            raise YochananofError(errors[0].get("message", "GraphQL error"))
        return body.get("data") or {}

    async def search(self, text: str) -> list[Product]:
        data = await self._graphql(_QUERY_SEARCH, {"search": text}, "ProductSearchWithoutFilters")
        raw = (data.get("productSearchWithoutFilters") or {}).get("products") or []
        return [p for p in (Product.from_api(r) for r in raw if r) if p is not None]

    async def product(self, sku: str) -> Product | None:
        data = await self._graphql(_QUERY_PRODUCT, {"sku": sku}, "ProductItem")
        raw = data.get("product")
        return Product.from_api(raw) if raw else None
