"""Decide which Yochananof product is the one in a Hatzi Hinam basket.

The confirmation email carries no barcode, only the product's name and manufacturer as
Hatzi Hinam writes them, so the match is by name. Two things keep it honest: a match is
graded rather than taken or dropped, so the card can show the doubtful ones as doubtful;
and sizes have to agree, because "שמפו 400 מ"ל" and "שמפו 700 מ"ל" share every word but
the one that decides the price.

A household can always overrule this with the `set_match` service; an override wins.
"""

from __future__ import annotations

from collections.abc import Iterable
from difflib import SequenceMatcher
import re

from .order_parser import OrderItem
from .yochananof import Product

MATCHED = "matched"
UNCERTAIN = "uncertain"
NO_MATCH = "none"

MATCH_THRESHOLD = 0.62
UNCERTAIN_THRESHOLD = 0.45

# Words that say nothing about which product it is. כשל"פ (kosher for Passover) appears
# on half of one shop's labels and none of the other's.
_NOISE = {"כשלפ", "כשר", "לפסח", "מארז", "יח", "יחידות", "של", "עם", "ב", "ו", "ה", "the"}

# Spellings of the same unit, folded to one so that sizes compare.
_UNIT_ALIASES = {
    "גרם": "ג",
    "גר": "ג",
    "ג": "ג",
    "g": "ג",
    "קג": "קג",
    "קילו": "קג",
    "kg": "קג",
    "מל": "מל",
    "ml": "מל",
    "ליטר": "ל",
    "ל": "ל",
    "l": "ל",
}

_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?%?|[^\W\d_]+", re.UNICODE)


def normalize(text: str | None) -> list[str]:
    """Lower-case word and number tokens, with quotes and geresh dropped inside words."""
    if not text:
        return []
    folded = re.sub(r"[\"'׳״`]", "", text.lower())
    # Yochananof appends this to every price-controlled product; it names no product, and
    # three extra words are enough to sink a short name like "חלב טרי 1%" below the line.
    folded = re.sub(r"מחיר\s+בפיקוח(\s+ממשלתי)?", " ", folded)
    return [t for t in _TOKEN_RE.findall(folded) if t not in _NOISE]


def _fold(word: str) -> str:
    # The conjunction ו is written onto the next word, and one shop writes "ולואיזה" where
    # the other writes "לואיזה": left alone, that one letter outweighed a matching pack size
    # and picked the 25-bag tea over the 50. Folded on both sides, so names that really
    # start with ו (ויסוצקי) still meet themselves.
    return word[1:] if word.startswith("ו") and len(word) > 3 else word


def _words(tokens: Iterable[str]) -> set[str]:
    return {_fold(t) for t in tokens if not t[0].isdigit() and t not in _UNIT_ALIASES}


def _sizes(tokens: list[str]) -> set[str]:
    """Numbers that describe the product (750, 3%, 32), with their unit when written."""
    sizes = set()
    for idx, tok in enumerate(tokens):
        if tok[0].isdigit():
            unit = _UNIT_ALIASES.get(tokens[idx + 1], "") if idx + 1 < len(tokens) else ""
            number = tok.rstrip("%")
            number = number.rstrip("0").rstrip(".") if "." in number else number
            sizes.add(number + ("%" if tok.endswith("%") else unit))
    return sizes


def _pack_sizes(tokens: list[str]) -> set[str]:
    """The sizes that say how much is in the pack, leaving out fat and alcohol percentages.

    A percentage tells two products apart when both say one (3% milk is not 1% milk), but
    a catalogue name that leaves it out is not hiding a different pack: Yochananof writes
    "נפוליאון גבינת שמנת" for the 25% one, and there is only one.
    """
    return {s for s in _sizes(tokens) if not s.endswith("%")}


def search_queries(item: OrderItem) -> list[str]:
    """What to type into Yochananof's search, most specific first."""
    name = re.sub(r'כשל"?פ', "", item.name).strip(" -")
    queries = [name]
    words = [t for t in normalize(name) if not t[0].isdigit()]
    if len(words) > 3:
        queries.append(" ".join(words[:3]))
    return queries


def score(item: OrderItem, product: Product) -> float:
    """0..1: how sure we are that product is the item."""
    item_tokens = normalize(item.name)
    product_tokens = normalize(product.name) + normalize(product.brand)
    item_words = _words(item_tokens)
    product_words = _words(product_tokens)
    if not item_words or not product_words:
        return 0.0

    # Coverage both ways, averaged: Hatzi Hinam's names run long ("ממרח אגוזי לוז עם
    # קקאו") where a catalogue says "ממרח נוטלה", so measuring only our side would fail
    # right answers. A short name matching too easily is what the size check is for.
    shared = len(item_words & product_words)
    coverage = (shared / len(item_words) + shared / len(product_words)) / 2
    likeness = SequenceMatcher(
        None, " ".join(sorted(item_words)), " ".join(sorted(_words(normalize(product.name))))
    ).ratio()
    result = 0.65 * coverage + 0.35 * likeness

    maker = _words(normalize(item.manufacturer))
    if maker and maker & product_words:
        result += 0.1

    item_sizes = _sizes(item_tokens)
    product_sizes = _sizes(normalize(product.name))
    if item_sizes and product_sizes and not item_sizes & product_sizes:
        result *= 0.5
    elif item_sizes and not product_sizes:
        # Mild, and percentages included: "0%" missing from a candidate is weak evidence
        # on its own (Yochananof leaves Napoleon's 25% out), but it is what keeps a mango
        # yogurt drink from passing for a diet yogurt that shares two words with it.
        result *= 0.85

    return min(result, 1.0)


# What Yochananof puts in the brand field of unbranded produce.
_GENERIC_BRAND = {"ללא", "מיתוג"}


def doubtful(item: OrderItem, product: Product) -> bool:
    """Reasons a good-reading match may still be another product.

    The name says a pack size the candidate does not ("50 שקיקים" against a box that may
    hold 25; a fat percentage does not count), or the candidate is plainly another brand:
    its brand appears nowhere in our name or manufacturer. Both read well and price
    differently, which is the costly mistake.
    """
    item_tokens = normalize(item.name)
    if _pack_sizes(item_tokens) and not _pack_sizes(normalize(product.name)):
        return True
    brand = _words(normalize(product.brand)) - _GENERIC_BRAND
    ours = _words(item_tokens) | _words(normalize(item.manufacturer))
    return bool(brand) and not brand & ours


def best_match(item: OrderItem, candidates: Iterable[Product]) -> tuple[Product | None, float, str]:
    """The likeliest candidate, its score, and whether to trust it."""
    best: Product | None = None
    best_score = 0.0
    for product in candidates:
        value = score(item, product)
        # Prefer something on the shelf when two candidates read the same.
        if value > best_score or (value == best_score and best and product.in_stock and not best.in_stock):
            best, best_score = product, value
    if best is None or best_score < UNCERTAIN_THRESHOLD:
        return None, best_score, NO_MATCH
    trusted = best_score >= MATCH_THRESHOLD and not doubtful(item, best)
    return best, best_score, MATCHED if trusted else UNCERTAIN


def item_key(name: str) -> str:
    """The key an override is stored under: the name as normalised, so spacing does not matter."""
    return " ".join(normalize(name)) or name.strip()
