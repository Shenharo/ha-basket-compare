"""Hatzi Hinam's published price and promotion files, for barcodes and deal terms.

The price-transparency law makes every large chain publish, per store, every product with
its barcode and price, and every promotion with its terms. Hatzi Hinam lists them at
/Prices and serves them from plain blob URLs that need no session. The order email names
a product but gives no barcode; its names are the same as the price file's, so the file
turns each line into a barcode, which matches Yochananof exactly where a name only guesses.

Store 103 is the online shop ("חצי חינם משלוחים", the only store of type 2): the prices an
order email quotes are its prices, not a branch's.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import gzip
import io
import re
from typing import Any
from xml.etree import ElementTree

import aiohttp

from .matcher import item_key

PRICES_URL = "https://shop.hazi-hinam.co.il/Prices"
CHAIN_ID = "7290700100008"
ONLINE_STORE = "103"

# A file's name carries its kind, store and time, and the time is the only way to tell the
# newest: there is no fixed "latest" address.
_FILE_RE = re.compile(
    r"https://[\w.-]+/[\w/-]*?(PriceFull|PromoFull)" + CHAIN_ID + r"-\d+-" + ONLINE_STORE + r"-(\d{8}-\d{6})\.gz"
)
# Listing filters, as the page's own form sends them: t=1 prices, t=2 promotions.
_KIND_FILTER = {"PriceFull": "1", "PromoFull": "2"}


# The price file is about ten megabytes unpacked.
_MAX_UNPACKED = 200 * 1024 * 1024


class HaziHinamError(Exception):
    """The files could not be listed, fetched or read."""


@dataclass
class Deal:
    """A promotion as the file states it: MinQty units for DiscountedPrice, all together."""

    description: str
    min_qty: float | None
    price: float | None
    club_only: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "description": self.description,
            "min_qty": self.min_qty,
            "price": self.price,
            "club_only": self.club_only,
        }


def latest_file(html: str, kind: str) -> str | None:
    """The newest file of this kind for the online store, among the links on a listing page."""
    newest: tuple[str, str] | None = None
    for found in _FILE_RE.finditer(html):
        if found.group(1) == kind and (newest is None or found.group(2) > newest[0]):
            newest = (found.group(2), found.group(0))
    return newest[1] if newest else None


def _text(element: ElementTree.Element, tag: str) -> str:
    return (element.findtext(tag) or "").strip()


def _number(text: str) -> float | None:
    try:
        return float(text) if text else None
    except ValueError:
        return None


def _iter_elements(data: bytes, tag: str):
    """Elements of one tag, freed as they are read: the price file is ten megabytes of XML."""
    for _, element in ElementTree.iterparse(io.BytesIO(data), events=("end",)):
        if element.tag == tag:
            yield element
            element.clear()


def parse_prices(data: bytes) -> dict[str, str]:
    """Barcode by name, under the exact name and its normalised key.

    Where two products share a name, the one sold most recently wins: it is the one the
    online shop is selling now.
    """
    best: dict[str, tuple[str, str]] = {}
    for item in _iter_elements(data, "Item"):
        code, name = _text(item, "ItemCode"), _text(item, "ItemName")
        if not code or not name:
            continue
        sold = _text(item, "LastSaleDateTime")
        for key in {name, item_key(name)}:
            if key not in best or sold > best[key][1]:
                best[key] = (code, sold)
    return {key: code for key, (code, _) in best.items()}


def parse_promotions(data: bytes, now: datetime) -> dict[str, Deal]:
    """The deal running now on each barcode; one open to everyone over a club-only one."""
    stamp = now.strftime("%Y-%m-%dT%H:%M:%S")
    deals: dict[str, Deal] = {}
    for promo in _iter_elements(data, "Promotion"):
        start, end = _text(promo, "PromotionStartDateTime"), _text(promo, "PromotionEndDateTime")
        if (start and start > stamp) or (end and end < stamp):
            continue
        description = _text(promo, "PromotionDescription")
        # 0 is everyone; any other club id limits the deal to its members.
        club_only = _text(promo, "ClubID") not in ("", "0")
        for item in promo.iter("PromotionItem"):
            code = _text(item, "ItemCode")
            if not code:
                continue
            deal = Deal(
                description=description,
                min_qty=_number(_text(item, "MinQty")),
                price=_number(_text(item, "DiscountedPrice")),
                club_only=club_only,
            )
            current = deals.get(code)
            if current is None or (current.club_only and not club_only):
                deals[code] = deal
    return deals


def _gunzip(data: bytes) -> bytes:
    """Unpack a file, refusing one that would unpack to far more than these ever are."""
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as packed:
        unpacked = packed.read(_MAX_UNPACKED + 1)
    if len(unpacked) > _MAX_UNPACKED:
        raise HaziHinamError("Hatzi Hinam's file is far larger than expected")
    return unpacked


class HaziHinamFiles:
    """The online store's latest price and promotion files, read into lookups."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session
        self.barcodes: dict[str, str] = {}
        self.deals: dict[str, Deal] = {}
        self.loaded_at: datetime | None = None
        self._files: dict[str, str] = {}

    def barcode_for(self, name: str) -> str | None:
        return self.barcodes.get(name.strip()) or self.barcodes.get(item_key(name))

    async def _get(self, url: str) -> bytes:
        try:
            async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=60)) as resp:
                if resp.status >= 400:
                    raise HaziHinamError(f"HTTP {resp.status} from {url.split('?')[0]}")
                return await resp.read()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HaziHinamError(f"Could not reach Hatzi Hinam: {err}") from err

    async def find_files(self, today: datetime) -> dict[str, str]:
        """The newest file of each kind, from today's listing or, early in the day, yesterday's."""
        found: dict[str, str] = {}
        for kind, type_filter in _KIND_FILTER.items():
            for day in (today, today.fromordinal(today.toordinal() - 1)):
                page = await self._get(f"{PRICES_URL}?d={day:%Y-%m-%d}&t={type_filter}&f=null")
                url = latest_file(page.decode("utf-8", "replace"), kind)
                if url:
                    found[kind] = url
                    break
        if "PriceFull" not in found:
            raise HaziHinamError("No price file for the online store in the last two days")
        return found

    async def download(self, url: str) -> bytes:
        return await self._get(url)

    def load(self, files: dict[str, str], price_gz: bytes, promo_gz: bytes | None, now: datetime) -> None:
        """Read downloaded files into the lookups. Blocking: run it in an executor."""
        try:
            barcodes = parse_prices(_gunzip(price_gz))
            deals = parse_promotions(_gunzip(promo_gz), now) if promo_gz else {}
        except (OSError, EOFError, ElementTree.ParseError) as err:
            raise HaziHinamError(f"Could not read Hatzi Hinam's files: {err}") from err
        self.barcodes, self.deals, self._files, self.loaded_at = barcodes, deals, files, now

    def unchanged(self, files: dict[str, str]) -> bool:
        return bool(self._files) and files == self._files
