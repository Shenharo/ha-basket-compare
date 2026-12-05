"""Matching Hatzi Hinam's names to Yochananof's products."""

from custom_components.basket_compare.matcher import (
    MATCHED,
    NO_MATCH,
    UNCERTAIN,
    best_match,
    item_key,
    normalize,
    score,
    search_queries,
)
from custom_components.basket_compare.order_parser import OrderItem
from custom_components.basket_compare.yochananof import Product


def product(name, brand=None, sku="1", price=10.0, regular=None, unit="יח'", in_stock=True):
    return Product(
        sku=sku,
        name=name,
        brand=brand,
        item_unit=unit,
        price=price,
        regular_price=regular,
        image_url=None,
        in_stock=in_stock,
    )


def item(name, manufacturer=None, quantity=1.0, unit="יח'", price=10.0):
    return OrderItem(name=name, manufacturer=manufacturer, quantity=quantity, unit=unit, price=price)


NUTELLA = item('נוטלה ממרח אגוזי לוז עם קקאו - 750 גרם כשל"פ', "נוטלה Nutella")


def test_normalize_drops_quotes_and_noise():
    assert normalize('חלב טרי קרטון 3% מהדרין כשל"פ') == ["חלב", "טרי", "קרטון", "3%", "מהדרין"]


def test_a_shorter_catalogue_name_still_matches():
    _found, value, status = best_match(NUTELLA, [product("ממרח נוטלה 750 גרם", "נוטלה")])
    assert status == MATCHED, value


def test_the_right_size_wins_over_the_wrong_one():
    small = product("ממרח נוטלה 350 גרם", "נוטלה", sku="small")
    large = product("ממרח נוטלה 750 ג'", "נוטלה", sku="large")
    found, _, _ = best_match(NUTELLA, [small, large])
    assert found.sku == "large"
    assert score(NUTELLA, small) < score(NUTELLA, large) / 1.5


def test_the_manufacturer_counts():
    milk = item('חלב טרי בקרטון 1% כשל"פ', "תנובה")
    tnuva = product("חלב טרי 1% בקרטון", "תנובה", sku="t")
    other = product("חלב טרי 1% בקרטון", "טרה", sku="o")
    assert best_match(milk, [other, tnuva])[0].sku == "t"


def test_something_unrelated_is_no_match():
    assert best_match(NUTELLA, [product("נייר טואלט 32 גלילים", "סנו")])[2] == NO_MATCH
    assert best_match(NUTELLA, [])[2] == NO_MATCH


def test_in_stock_breaks_a_tie():
    a = product("מלפפון", sku="gone", in_stock=False)
    b = product("מלפפון", sku="here")
    assert best_match(item("מלפפון"), [a, b])[0].sku == "here"


def test_queries_go_from_specific_to_broad():
    assert search_queries(NUTELLA) == [
        "נוטלה ממרח אגוזי לוז עם קקאו - 750 גרם",
        "נוטלה ממרח אגוזי",
    ]
    assert search_queries(item("מלפפון")) == ["מלפפון"]


def test_item_key_ignores_spacing_and_quotes():
    assert item_key('חלב  טרי 3% כשל"פ') == item_key("חלב טרי 3%")


def test_a_size_we_cannot_confirm_is_uncertain():
    tea = item("תה ירוק לימונית ולואיזה 50 שקיקים", "ויסוצקי ירוק")
    found, _, status = best_match(tea, [product("תה ירוק לימונית ולואיזה", "ויסוצקי")])
    assert found is not None
    assert status == UNCERTAIN


def test_another_brand_is_uncertain():
    olives = item("טבעות זיתים ירוקים", "מוטולה")
    assert best_match(olives, [product("טבעות זיתים ירוקים 560 גרם", "בית השיטה")])[2] == UNCERTAIN


def test_a_brand_named_in_our_name_is_the_same_brand():
    # Hatzi Hinam says the maker (תלמה); Yochananof says the brand (כיפלי), which our name has.
    kipli = item("חטיף כיפלי בטעם גריל", "תלמה")
    assert best_match(kipli, [product("כיפלי גריל", "כיפלי")])[2] == MATCHED


def test_unbranded_produce_is_not_another_brand():
    assert best_match(item("בננה"), [product("בננה", "ללא מיתוג", sku="623")])[2] == MATCHED


def test_a_fat_percentage_the_catalogue_leaves_out_is_not_a_doubt():
    napoleon = item("נפוליאון גבינת שמנת בטעם טבעי 25%", "תנובה")
    assert best_match(napoleon, [product("נפוליאון גבינת שמנת בטעם טבעי", "נפוליאון")])[2] == MATCHED


def test_a_different_fat_percentage_is_still_another_product():
    milk = item("חלב טרי בקרטון 1%", "תנובה")
    found, _, _ = best_match(
        milk,
        [product("חלב טרי 3% שומן", "חלב תנובה", sku="3"), product("חלב טרי 1% שומן", "חלב תנובה", sku="1")],
    )
    assert found is not None and found.sku == "1"


def test_a_percentage_missing_still_weighs_against_a_weak_candidate():
    diet = item('יופלה יוגורט דיאט אננס 0% שומן כשל"פ', "יופלה Yoplait")
    assert best_match(diet, [product("משקה יוגורט GO בטעם מנגו אננס", "יופלה")])[2] != MATCHED


def test_a_word_with_vav_in_front_is_the_same_word():
    tea = item("תה ירוק לימונית ולואיזה 50 שקיקים", "ויסוצקי ירוק")
    found, _, status = best_match(
        tea,
        [
            product("תה ירוק לימונית ולואיזה", "ויסוצקי", sku="25"),
            product("תה ירוק לימונית לואיזה 50", "ויסוצקי", sku="50"),
        ],
    )
    assert found is not None and found.sku == "50"
    assert status == MATCHED
