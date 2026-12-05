"""Yochananof's public product search, for prices only.

The queries and the response shape are the ones the Yochananof integration
(github.com/saarglobin/yochananof_ha) already uses against the same GraphQL endpoint,
plus `discount_details`, which the shop's own site asks for to print its multi-buy deals.
Searching the catalogue needs no account, so comparing prices does not need the
Yochananof integration installed; only sending items to its shopping list does, and that
goes through its own `yochananof.add_item` service rather than a copy of its client.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import Any

import aiohttp

from .order_parser import is_weighed

GRAPHQL_URL = "https://api.yochananof.co.il/graphql"

_PRODUCT_FIELDS = """
name
sku
brand
item_unit
stock_status
small_image { url }
discount_details { description is_loyalty_only }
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


# A multi-buy is not in any price field: final_price stays the single-unit price and the
# deal comes only as the label the shop prints, "2 יח' ב- ‏35 ₪", bidi mark included.
# A one-unit sale reads "במבצע 22.90 ₪", also with the price left in final_price unchanged.
_DEAL_RE = re.compile(r"(?:(\d+)\s*יח['׳’]?\s*)?(?:במבצע|ב-?)\s*(\d+(?:\.\d+)?)")
_BIDI_MARKS = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def parse_deal(text: str | None) -> tuple[int, float] | None:
    """How many for how much, from a deal label; None for a label that says neither."""
    if not text:
        return None
    found = _DEAL_RE.search(_BIDI_MARKS.sub("", text))
    if not found:
        return None
    return int(found.group(1) or 1), float(found.group(2))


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
    deal: str | None = None
    deal_loyalty_only: bool = False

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
        """A lower price per unit, or a deal of any kind on the label."""
        cheaper = self.price is not None and self.regular_price is not None and self.price < self.regular_price
        return cheaper or self.deal is not None

    def _multi_buy(self) -> tuple[int, float] | None:
        """The deal as a count and a total, when anyone can have it and it is cheaper."""
        terms = parse_deal(self.deal)
        if terms is None or self.deal_loyalty_only or self.weighed or self.price is None:
            return None
        count, total = terms
        return terms if total < count * self.price else None

    def price_for(self, quantity: float) -> float | None:
        """What this quantity costs, with the multi-buy applied to every full set of it.

        Club-only deals are left out: whether the household is in Yochananof's club is not
        something this side can know, and a saving it may not get is the wrong way to err.
        """
        if self.price is None:
            return None
        terms = self._multi_buy()
        if terms is None:
            return self.price * quantity
        count, total = terms
        sets = int(quantity // count)
        return sets * total + (quantity - sets * count) * self.price

    def to_dict(self) -> dict[str, Any]:
        terms = self._multi_buy()
        return {
            **asdict(self),
            "on_sale": self.on_sale,
            "weighed": self.weighed,
            "deal_count": terms[0] if terms else None,
            "deal_price": terms[1] if terms else None,
        }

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
            deal=_BIDI_MARKS.sub("", (data.get("discount_details") or {}).get("description") or "").strip() or None,
            deal_loyalty_only=bool((data.get("discount_details") or {}).get("is_loyalty_only")),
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
