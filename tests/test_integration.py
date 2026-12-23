"""The integration inside Home Assistant: setup, entities, services."""

from pathlib import Path
from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.basket_compare.const import DOMAIN
from custom_components.basket_compare.hazi_hinam import HaziHinamError, HaziHinamFiles
from custom_components.basket_compare.mail import MailAuthError, UnverifiedOrderError
from custom_components.basket_compare.order_parser import parse_order_html
from custom_components.basket_compare.yochananof import Product

FIXTURE = Path(__file__).parent / "fixtures" / "order_confirmation.html"

# Two products Yochananof "has": one cheaper than Hatzi Hinam, one on sale but dearer.
CATALOG = {
    "פיניש פאוור טבליות למדיח בניחוח מרענן 40 יחידות": Product(
        sku="7290112345678",
        name="פיניש פאוור טבליות למדיח מרענן 40 יח'",
        brand="פיניש",
        item_unit="יח'",
        price=29.9,
        regular_price=49.9,
        image_url=None,
        in_stock=True,
    ),
    "נוטלה ממרח אגוזי לוז עם קקאו - 750 גרם": Product(
        sku="80177173",
        name="ממרח נוטלה 750 גרם",
        brand="נוטלה",
        item_unit="יח'",
        price=24.9,
        regular_price=29.9,
        image_url=None,
        in_stock=True,
    ),
}


def _order():
    order = parse_order_html(FIXTURE.read_text(encoding="utf-8"))
    order.email_message_id = "<a@x>"
    return order


@pytest.fixture
def mock_sources():
    async def search(text):
        return [p for name, p in CATALOG.items() if name.startswith(text)]

    async def product(sku):
        return next((p for p in CATALOG.values() if p.sku == sku), None)

    with (
        patch("custom_components.basket_compare.coordinator.fetch_latest_order", return_value=_order()) as fetch,
        patch("custom_components.basket_compare.coordinator.YochananofCatalog") as catalog_cls,
        # Hatzi Hinam's files are their own test; here the comparison runs by name.
        patch.object(HaziHinamFiles, "find_files", AsyncMock(side_effect=HaziHinamError("offline"))),
    ):
        catalog = catalog_cls.return_value
        catalog.search = AsyncMock(side_effect=search)
        catalog.product = AsyncMock(side_effect=product)
        yield fetch, catalog


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Basket Compare",
        unique_id="me@example.com",
        data={CONF_USERNAME: "me@example.com", CONF_PASSWORD: "abcdabcdabcdabcd"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_config_flow_checks_the_mailbox(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM

    with patch("custom_components.basket_compare.config_flow.check_mailbox", side_effect=MailAuthError("no")):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_USERNAME: "me@example.com", CONF_PASSWORD: "wrong"}
        )
    assert result["errors"] == {"base": "invalid_auth"}

    with (
        patch("custom_components.basket_compare.config_flow.check_mailbox", return_value=3),
        patch("custom_components.basket_compare.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: "Me@Example.com", CONF_PASSWORD: "abcd efgh ijkl mnop"},
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_PASSWORD] == "abcdefghijklmnop"
    assert result["result"].unique_id == "me@example.com"


async def test_entities_show_the_order_and_the_comparison(hass: HomeAssistant, mock_sources):
    await _setup(hass)

    total = hass.states.get("sensor.basket_compare_order_total")
    assert float(total.state) == 1117.0
    assert total.attributes["order_number"] == "8509581"
    assert "address" not in str(total.attributes)

    saving = hass.states.get("sensor.basket_compare_saving_by_splitting")
    attrs = saving.attributes
    assert attrs["basket_compare"] is True
    assert attrs["items_count"] == 49
    assert attrs["compared_count"] == 2
    # Finish: 34.90 here, 29.90 there. Nutella: 19.90 here (a deal), 24.90 there.
    assert float(saving.state) == 5.0
    assert attrs["cheaper_at_yochananof_count"] == 1
    assert attrs["yochananof_deals_count"] == 2
    assert attrs["split_recommended"] is False

    items = await hass.services.async_call(
        "todo", "get_items", {"entity_id": "todo.basket_compare_order"}, blocking=True, return_response=True
    )
    rows = items["todo.basket_compare_order"]["items"]
    assert len(rows) == 49
    finish = next(r for r in rows if r["summary"].startswith("פיניש"))
    assert "זול ביוחננוף ב-₪5.00" in finish["description"]


async def test_an_unchanged_basket_is_not_looked_up_again(hass: HomeAssistant, mock_sources):
    _, catalog = mock_sources
    entry = await _setup(hass)
    searches = catalog.search.await_count
    await entry.runtime_data.async_refresh()
    assert catalog.search.await_count == searches

    await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)
    assert catalog.search.await_count > searches


async def test_set_match_pins_and_ignores(hass: HomeAssistant, mock_sources):
    await _setup(hass)
    name = "פיניש פאוור טבליות למדיח בניחוח מרענן 40 יחידות"

    await hass.services.async_call(DOMAIN, "set_match", {"item": name, "ignore": True}, blocking=True)
    attrs = hass.states.get("sensor.basket_compare_saving_by_splitting").attributes
    row = next(r for r in attrs["items"] if r["name"] == name)
    assert row["match"] == "ignored"
    assert attrs["compared_count"] == 1

    await hass.services.async_call(DOMAIN, "set_match", {"item": name, "sku": "80177173"}, blocking=True)
    row = next(
        r for r in hass.states.get("sensor.basket_compare_saving_by_splitting").attributes["items"] if r["name"] == name
    )
    assert row["match"] == "manual"
    assert row["yochananof"]["sku"] == "80177173"

    await hass.services.async_call(DOMAIN, "set_match", {"item": name}, blocking=True)
    row = next(
        r for r in hass.states.get("sensor.basket_compare_saving_by_splitting").attributes["items"] if r["name"] == name
    )
    assert row["match"] == "matched"


async def test_send_needs_yochananof_then_sends_the_cheaper_lines(hass: HomeAssistant, mock_sources):
    await _setup(hass)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "send_to_yochananof", {}, blocking=True)

    calls: list[ServiceCall] = []

    async def add_item(call: ServiceCall):
        calls.append(call)

    hass.services.async_register("yochananof", "add_item", add_item, supports_response=SupportsResponse.NONE)

    response = await hass.services.async_call(DOMAIN, "send_to_yochananof", {}, blocking=True, return_response=True)
    assert response["sent"] == 1
    assert [dict(c.data) for c in calls] == [{"sku": "7290112345678", "quantity": 1}]

    calls.clear()
    await hass.services.async_call(DOMAIN, "send_to_yochananof", {"which": "deals"}, blocking=True)
    assert {c.data["sku"] for c in calls} == {"7290112345678", "80177173"}


async def test_a_refused_password_asks_for_a_new_one(hass: HomeAssistant):
    with patch("custom_components.basket_compare.coordinator.fetch_latest_order", side_effect=MailAuthError("no")):
        entry = MockConfigEntry(
            domain=DOMAIN,
            title="Basket Compare",
            unique_id="me@example.com",
            data={CONF_USERNAME: "me@example.com", CONF_PASSWORD: "x"},
        )
        entry.add_to_hass(hass)
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == "reauth" for f in flows)


async def test_a_refused_order_email_is_reported_under_repairs(hass: HomeAssistant):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Basket Compare",
        unique_id="me@example.com",
        data={CONF_USERNAME: "me@example.com", CONF_PASSWORD: "x"},
    )
    entry.add_to_hass(hass)
    fetch = "custom_components.basket_compare.coordinator.fetch_latest_order"
    with patch(fetch, side_effect=UnverifiedOrderError("no")):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, "unverified_order")
    with patch(fetch, return_value=None):
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, "unverified_order") is None


async def test_a_barcode_from_hatzi_hinam_matches_exactly(hass: HomeAssistant, mock_sources):
    import gzip

    # Yochananof names this product nothing like the order does: only the barcode can match it.
    prices = gzip.compress(
        '<Root><Items><Item><ItemCode>7290001491096</ItemCode><ItemName>נוטלה ממרח אגוזי לוז עם קקאו - 750 גרם כשל"פ'
        "</ItemName><LastSaleDateTime>2026-12-04T09:44:00</LastSaleDateTime></Item></Items></Root>".encode()
    )
    promos = gzip.compress(
        "<Root><Promotions><Promotion><PromotionDescription>נוטלה 2 ב-40</PromotionDescription><ClubID>0</ClubID>"
        "<PromotionItems><PromotionItem><ItemCode>7290001491096</ItemCode><MinQty>2</MinQty>"
        "<DiscountedPrice>40.00</DiscountedPrice></PromotionItem></PromotionItems></Promotion></Promotions></Root>".encode()
    )
    exact = Product(
        sku="7290001491096",
        name="שוקולד להשחר",
        brand=None,
        item_unit="יח'",
        price=19.0,
        regular_price=19.0,
        image_url=None,
        in_stock=True,
    )
    _, catalog = mock_sources
    original = catalog.product.side_effect

    async def product(sku):
        return exact if sku == exact.sku else await original(sku)

    catalog.product.side_effect = product
    files = {"PriceFull": "https://blob/p.gz", "PromoFull": "https://blob/q.gz"}
    with (
        patch.object(HaziHinamFiles, "find_files", AsyncMock(return_value=files)),
        patch.object(
            HaziHinamFiles, "download", AsyncMock(side_effect=lambda url: prices if "p.gz" in url else promos)
        ),
    ):
        await _setup(hass)

    state = hass.states.get("sensor.basket_compare_saving_by_splitting")
    assert state.attributes["barcode_count"] == 1
    nutella = next(r for r in state.attributes["items"] if r["name"].startswith("נוטלה"))
    assert nutella["barcode"] == "7290001491096"
    assert nutella["match"] == "matched" and nutella["yochananof"]["sku"] == "7290001491096"
    assert nutella["deal"]["description"] == "נוטלה 2 ב-40" and nutella["deal"]["min_qty"] == 2
