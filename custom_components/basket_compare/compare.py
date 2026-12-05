"""Put a Hatzi Hinam basket next to Yochananof's prices for the same products.

Only like is compared with like. A line is left out of the totals when there is no
trusted product for it, when Yochananof has no price, or when the two shops count it
differently: Hatzi Hinam sells cucumbers by the unit and Yochananof by the kilogram, and
dividing one by the other would invent a saving that is not there.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .matcher import MATCHED, NO_MATCH, UNCERTAIN
from .order_parser import Order, OrderItem
from .yochananof import Product

MANUAL = "manual"
IGNORED = "ignored"
LOOKUP_FAILED = "error"

HAZI_HINAM = "hazi_hinam"
YOCHANANOF = "yochananof"
SAME = "same"

# Prices this close are the same price for the purpose of choosing a shop.
_SAME_PRICE_MARGIN = 0.05

# A unit price this many times dearer or cheaper than ours is almost always another pack
# size (a six-pack for one bottle), not a real difference in price.
_PACK_SIZE_RATIO = 2.5


@dataclass
class ItemMatch:
    """What the matcher (or the household) decided for one line of the basket."""

    product: Product | None
    status: str
    score: float = 0.0


def _row(item: OrderItem, match: ItemMatch) -> dict[str, Any]:
    product = match.product
    row: dict[str, Any] = {
        **item.to_dict(),
        "match": match.status,
        "confidence": round(match.score, 2),
        "yochananof": product.to_dict() if product else None,
        "yochananof_price": None,
        "difference": None,
        "cheaper": None,
        "comparable": False,
        # In the totals and the split: comparable, and a match we trust.
        "counted": False,
        "reason": None,
    }

    if match.status in (NO_MATCH, IGNORED, LOOKUP_FAILED) or product is None:
        row["reason"] = {
            IGNORED: "ignored",
            LOOKUP_FAILED: "lookup_failed",
        }.get(match.status, "not_found")
        return row
    if product.price is None:
        row["reason"] = "no_price"
        return row
    if item.weighed != product.weighed:
        row["reason"] = "different_units"
        return row

    yochananof_price = round(product.price_for(item.quantity), 2)
    difference = round(yochananof_price - item.price, 2)
    status = match.status
    ratio = product.price / item.unit_price if item.unit_price else 1.0
    if status == MATCHED and not 1 / _PACK_SIZE_RATIO <= ratio <= _PACK_SIZE_RATIO:
        status = UNCERTAIN
        row["match"] = UNCERTAIN
        row["reason"] = "price_gap"
    row.update(
        counted=status != UNCERTAIN,
        yochananof_price=yochananof_price,
        difference=difference,
        comparable=True,
        cheaper=(SAME if abs(difference) <= _SAME_PRICE_MARGIN else YOCHANANOF if difference < 0 else HAZI_HINAM),
    )
    return row


def compare(order: Order, matches: list[ItemMatch], split_threshold: float) -> dict[str, Any]:
    """Rows for every line, and the totals that the sensors and the card show."""
    rows = [_row(item, match) for item, match in zip(order.items, matches, strict=True)]
    # Doubtful matches are shown with their price, but a guess does not get to move the
    # totals or recommend a second shop.
    compared = [r for r in rows if r["counted"]]
    cheaper_there = [r for r in compared if r["cheaper"] == YOCHANANOF]
    split_saving = round(sum(-r["difference"] for r in cheaper_there), 2)

    return {
        "items": rows,
        "items_count": len(rows),
        "compared_count": len(compared),
        "uncertain_count": sum(1 for r in rows if r["match"] == UNCERTAIN),
        "unmatched_count": sum(1 for r in rows if r["match"] == NO_MATCH),
        "hazi_hinam_compared_total": round(sum(r["price"] for r in compared), 2),
        "yochananof_compared_total": round(sum(r["yochananof_price"] for r in compared), 2),
        "cheaper_at_yochananof_count": len(cheaper_there),
        "cheaper_at_hazi_hinam_count": sum(1 for r in compared if r["cheaper"] == HAZI_HINAM),
        "split_saving": split_saving,
        "split_threshold": split_threshold,
        # A second shop means a second delivery or a second trip; below the threshold
        # the saving does not pay for that, however many lines are cheaper.
        "split_recommended": bool(cheaper_there) and split_saving >= split_threshold,
        "yochananof_deals_count": sum(
            1 for r in rows if r["yochananof"] and r["yochananof"]["on_sale"] and r["match"] != IGNORED
        ),
    }


__all__ = [
    "HAZI_HINAM",
    "IGNORED",
    "LOOKUP_FAILED",
    "MANUAL",
    "MATCHED",
    "NO_MATCH",
    "SAME",
    "UNCERTAIN",
    "YOCHANANOF",
    "ItemMatch",
    "compare",
]
