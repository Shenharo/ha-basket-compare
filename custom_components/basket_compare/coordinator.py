"""Keep the latest order and its Yochananof comparison up to date."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .compare import IGNORED, LOOKUP_FAILED, MANUAL, ItemMatch, compare
from .const import (
    CONF_FOLDER,
    CONF_IMAP_PORT,
    CONF_IMAP_SERVER,
    CONF_SCAN_INTERVAL,
    CONF_SENDER,
    CONF_SPLIT_THRESHOLD,
    DEFAULT_FOLDER,
    DEFAULT_IMAP_PORT,
    DEFAULT_IMAP_SERVER,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SENDER,
    DEFAULT_SPLIT_THRESHOLD,
    DOMAIN,
    HAZI_HINAM_REFRESH,
    LOOKUP_CONCURRENCY,
    PRICE_REFRESH,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from .hazi_hinam import HaziHinamError, HaziHinamFiles
from .mail import MailAuthError, MailError, MailSettings, UnverifiedOrderError, fetch_latest_order
from .matcher import MATCHED, UNCERTAIN, best_match, item_key, search_queries
from .order_parser import Order, OrderItem
from .yochananof import Product, YochananofCatalog, YochananofError

_LOGGER = logging.getLogger(__name__)


@dataclass
class BasketData:
    """What the entities show."""

    order: Order | None
    comparison: dict[str, Any] | None
    prices_checked: datetime | None
    yochananof_error: str | None = None

    @property
    def upcoming(self) -> bool:
        """Whether the order is still to be delivered (otherwise it is the last one)."""
        if self.order is None or self.order.delivery_date is None:
            return False
        return self.order.delivery_date >= dt_util.now().date()


def option(entry: ConfigEntry, key: str, default: Any) -> Any:
    """Options override the data the entry was created with."""
    return entry.options.get(key, entry.data.get(key, default))


class BasketCoordinator(DataUpdateCoordinator[BasketData]):
    """Read the mailbox; when the basket changes, or prices are stale, compare again."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=option(entry, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
        )
        self.catalog = YochananofCatalog(async_get_clientsession(hass))
        self.hazi_hinam = HaziHinamFiles(async_get_clientsession(hass))
        self._hazi_hinam_tried: datetime | None = None
        self.hazi_hinam_error: str | None = None
        self._store: Store[dict[str, dict[str, str]]] = Store(hass, STORAGE_VERSION, f"{STORAGE_KEY}.{entry.entry_id}")
        # item key -> Yochananof SKU, or "" for "do not compare this one".
        self.overrides: dict[str, str] = {}
        self._compared_signature: tuple[Any, ...] | None = None
        # Search results by item key, so an edit that adds one product searches for one.
        self._found: dict[str, tuple[Product | None, float, str]] = {}
        self._found_at: datetime | None = None
        # Yochananof's product for each Hatzi Hinam barcode, or None where it has none.
        self._by_code: dict[str, Product | None] = {}

    async def async_load_overrides(self) -> None:
        stored = await self._store.async_load() or {}
        self.overrides = dict(stored.get("overrides", {}))

    async def async_set_override(self, name: str, sku: str | None) -> None:
        """Pin an item to a SKU, ignore it (""), or forget the pin (None); then compare again."""
        key = item_key(name)
        if sku is None:
            self.overrides.pop(key, None)
        else:
            self.overrides[key] = sku
        await self._store.async_save({"overrides": self.overrides})
        self._compared_signature = None
        await self.async_refresh()

    async def async_refresh_prices(self) -> None:
        """Read the mailbox and look every price up again, now."""
        self._found_at = None
        self._compared_signature = None
        await self.async_refresh()

    def _mail_settings(self) -> MailSettings:
        entry = self.config_entry
        return MailSettings(
            server=entry.data.get(CONF_IMAP_SERVER, DEFAULT_IMAP_SERVER),
            port=entry.data.get(CONF_IMAP_PORT, DEFAULT_IMAP_PORT),
            username=entry.data[CONF_USERNAME],
            password=entry.data[CONF_PASSWORD],
            folder=option(entry, CONF_FOLDER, DEFAULT_FOLDER),
            sender=option(entry, CONF_SENDER, DEFAULT_SENDER),
        )

    def _report_unverified(self, refused: bool) -> None:
        """Say so when an order email was refused: a forgery, or the shop changed how it sends."""
        if refused:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                "unverified_order",
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="unverified_order",
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, "unverified_order")

    async def _async_update_data(self) -> BasketData:
        try:
            order = await self.hass.async_add_executor_job(fetch_latest_order, self._mail_settings())
        except MailAuthError as err:
            raise ConfigEntryAuthFailed(f"The mailbox refused the login: {err}") from err
        except MailError as err:
            self._report_unverified(isinstance(err, UnverifiedOrderError))
            raise UpdateFailed(f"Could not read the mailbox: {err}") from err
        self._report_unverified(order is not None and order.newer_unverified)

        if order is None:
            return BasketData(order=None, comparison=None, prices_checked=None)

        await self._refresh_hazi_hinam()
        for item in order.items:
            item.barcode = self.hazi_hinam.barcode_for(item.name)
            deal = self.hazi_hinam.deals.get(item.barcode) if item.barcode else None
            item.deal = deal.to_dict() if deal else None

        threshold = float(option(self.config_entry, CONF_SPLIT_THRESHOLD, DEFAULT_SPLIT_THRESHOLD))
        signature = (
            order.email_message_id,
            order.items_total,
            len(order.items),
            threshold,
            self.hazi_hinam.loaded_at,
        )
        previous = self.data
        now = dt_util.utcnow()
        if (
            previous is not None
            and previous.comparison is not None
            and signature == self._compared_signature
            and previous.prices_checked is not None
            and now - previous.prices_checked < PRICE_REFRESH
        ):
            # Same basket, fresh prices: only the delivery details can have moved.
            return BasketData(order, previous.comparison, previous.prices_checked)

        # A different basket keeps the search cache, since most lines are the same products
        # as last time; prices older than PRICE_REFRESH do not survive, whichever basket.
        if self._found_at is None or now - self._found_at >= PRICE_REFRESH:
            self._found.clear()
            self._by_code.clear()
            self._found_at = now

        matches, error = await self._match_all(order.items)
        self._compared_signature = signature
        return BasketData(
            order=order,
            comparison=compare(order, matches, threshold),
            prices_checked=self._found_at,
            yochananof_error=error,
        )

    async def _refresh_hazi_hinam(self) -> None:
        """Read Hatzi Hinam's newest files when they are due; without them, match by name.

        A failure is not the order's failure: the comparison still works by name, as it
        did before these files were read, and the next try waits as long as a success.
        """
        now = dt_util.now()
        if self._hazi_hinam_tried is not None and now - self._hazi_hinam_tried < HAZI_HINAM_REFRESH:
            return
        self._hazi_hinam_tried = now
        files = self.hazi_hinam
        try:
            found = await files.find_files(now)
            if files.unchanged(found):
                return
            price_gz = await files.download(found["PriceFull"])
            promo_gz = await files.download(found["PromoFull"]) if "PromoFull" in found else None
            await self.hass.async_add_executor_job(files.load, found, price_gz, promo_gz, now)
            self.hazi_hinam_error = None
        except HaziHinamError as err:
            self.hazi_hinam_error = str(err)
            _LOGGER.warning("Matching by name only: %s", err)

    async def _match_all(self, items: list[OrderItem]) -> tuple[list[ItemMatch], str | None]:
        semaphore = asyncio.Semaphore(LOOKUP_CONCURRENCY)
        errors: list[str] = []

        async def one(item: OrderItem) -> ItemMatch:
            async with semaphore:
                try:
                    return await self._match(item)
                except YochananofError as err:
                    errors.append(str(err))
                    return ItemMatch(product=None, status=LOOKUP_FAILED)

        matches = list(await asyncio.gather(*(one(item) for item in items)))
        if errors:
            _LOGGER.warning(
                "Yochananof did not answer for %d of %d products: %s",
                len(errors),
                len(items),
                errors[0],
            )
        # One failure is a product; every failure is Yochananof, and worth saying on the card.
        return matches, errors[0] if errors and len(errors) == len(items) else None

    async def _match(self, item: OrderItem) -> ItemMatch:
        key = item_key(item.name)
        pinned = self.overrides.get(key)
        if pinned == "":
            return ItemMatch(product=None, status=IGNORED)
        if pinned:
            product = await self.catalog.product(pinned)
            return ItemMatch(product=product, status=MANUAL if product else LOOKUP_FAILED, score=1.0)

        # The same barcode is the same product; nothing to guess.
        if item.barcode and (found := await self._by_barcode(item.barcode)) is not None:
            return ItemMatch(product=found, status=MATCHED, score=1.0)

        if key not in self._found:
            candidates: dict[str, Product] = {}
            for query in search_queries(item):
                for product in await self.catalog.search(query):
                    candidates.setdefault(product.sku, product)
                found = best_match(item, candidates.values())
                if found[2] == MATCHED:
                    break
            self._found[key] = best_match(item, candidates.values())
        product, value, status = self._found[key]
        if item.barcode and status == MATCHED:
            # We know the barcode and Yochananof does not carry it, so what reads the same
            # is another product: a pack size or a private label. Worth showing, not trusting.
            status = UNCERTAIN
        return ItemMatch(product=product, status=status, score=value)

    async def _by_barcode(self, barcode: str) -> Product | None:
        if barcode not in self._by_code:
            try:
                self._by_code[barcode] = await self.catalog.product(barcode)
            except YochananofError:
                # Asking for a SKU Yochananof never had can fail rather than come back
                # empty; the name search that follows still reports a real outage.
                self._by_code[barcode] = None
        return self._by_code[barcode]
