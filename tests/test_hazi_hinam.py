"""Hatzi Hinam's published files: finding the newest, reading barcodes and deals."""

from datetime import datetime
import gzip

import pytest

from custom_components.basket_compare import hazi_hinam
from custom_components.basket_compare.hazi_hinam import latest_file, parse_prices, parse_promotions

BLOB = "https://hazihinamprod01.blob.core.windows.net/regulatories/"

LISTING = f"""
<tr><td>05-12-2026 11:08</td><td>103</td><td>PriceFull7290700100008-000-103-20261205-110821</td>
<td><a href="{BLOB}PriceFull7290700100008-000-103-20261205-110821.gz">הורדה</a></td></tr>
<tr><td>05-12-2026 05:08</td><td>103</td>
<td><a href="{BLOB}PriceFull7290700100008-000-103-20261205-050811.gz">הורדה</a></td></tr>
<tr><td>05-12-2026 11:20</td><td>201</td>
<td><a href="{BLOB}PriceFull7290700100008-000-201-20261205-112000.gz">הורדה</a></td></tr>
<tr><td><a href="{BLOB}PromoFull7290700100008-000-103-20261205-110839.gz">הורדה</a></td></tr>
"""


def test_the_newest_file_of_the_online_store_is_chosen():
    assert latest_file(LISTING, "PriceFull") == f"{BLOB}PriceFull7290700100008-000-103-20261205-110821.gz"
    assert latest_file(LISTING, "PromoFull") == f"{BLOB}PromoFull7290700100008-000-103-20261205-110839.gz"
    assert latest_file("<html></html>", "PriceFull") is None


PRICES = """<Root><Items>
<Item><ItemCode>7290000347752</ItemCode><ItemName>תה ירוק לימונית ולואיזה</ItemName>
<LastSaleDateTime>2026-12-04T10:04:00.000</LastSaleDateTime></Item>
<Item><ItemCode>7290001491096</ItemCode><ItemName>תה ירוק לימונית ולואיזה 50 שקיקים</ItemName>
<LastSaleDateTime>2026-12-04T09:44:00.000</LastSaleDateTime></Item>
<Item><ItemCode>111</ItemCode><ItemName>חלב טרי קרטון 3% מהדרין כשל"פ</ItemName>
<LastSaleDateTime>2025-01-01T00:00:00.000</LastSaleDateTime></Item>
<Item><ItemCode>222</ItemCode><ItemName>חלב טרי קרטון 3% מהדרין כשל"פ</ItemName>
<LastSaleDateTime>2026-12-01T00:00:00.000</LastSaleDateTime></Item>
</Items></Root>""".encode()


def test_names_give_barcodes_and_the_pack_size_tells_them_apart():
    barcodes = parse_prices(PRICES)
    assert barcodes["תה ירוק לימונית ולואיזה 50 שקיקים"] == "7290001491096"
    assert barcodes["תה ירוק לימונית ולואיזה"] == "7290000347752"


def test_of_two_products_with_one_name_the_one_selling_now_wins():
    assert parse_prices(PRICES)['חלב טרי קרטון 3% מהדרין כשל"פ'] == "222"


def _promo(code, description, club="0", start="2026-11-30T00:00:00", end="2027-01-03T23:59:59", qty="2", price="42"):
    return f"""<Promotion><PromotionDescription>{description}</PromotionDescription>
<PromotionStartDateTime>{start}</PromotionStartDateTime><PromotionEndDateTime>{end}</PromotionEndDateTime>
<ClubID>{club}</ClubID><Groups><Group><PromotionItems><PromotionItem><ItemCode>{code}</ItemCode>
<MinQty>{qty}</MinQty><DiscountedPrice>{price}</DiscountedPrice></PromotionItem></PromotionItems></Group></Groups>
</Promotion>"""


NOW = datetime(2026, 12, 5, 12, 0)


def test_a_promotion_gives_its_terms():
    data = f"<Root><Promotions>{_promo('7290000347752', 'תה ירוק ויסוצקי 2 ב-42')}</Promotions></Root>".encode()
    deal = parse_promotions(data, NOW)["7290000347752"]
    assert (deal.description, deal.min_qty, deal.price, deal.club_only) == ("תה ירוק ויסוצקי 2 ב-42", 2, 42, False)


def test_promotions_not_running_today_are_left_out():
    data = (
        "<Root><Promotions>"
        + _promo("1", "ended", end="2026-12-01T23:59:59")
        + _promo("2", "not yet", start="2026-12-10T00:00:00")
        + "</Promotions></Root>"
    ).encode()
    assert parse_promotions(data, NOW) == {}


def test_a_deal_for_everyone_beats_a_club_deal():
    data = (
        "<Root><Promotions>"
        + _promo("1", "club", club="3", price="30")
        + _promo("1", "everyone", price="42")
        + "</Promotions></Root>"
    ).encode()
    assert parse_promotions(data, NOW)["1"].description == "everyone"


def test_a_file_that_unpacks_far_too_large_is_refused(monkeypatch):
    monkeypatch.setattr(hazi_hinam, "_MAX_UNPACKED", 1000)
    with pytest.raises(hazi_hinam.HaziHinamError):
        hazi_hinam._gunzip(gzip.compress(b"\0" * 1001))
    assert hazi_hinam._gunzip(gzip.compress(b"ok")) == b"ok"
