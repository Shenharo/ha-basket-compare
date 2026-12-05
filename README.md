# Basket Compare for Home Assistant

Your current **Hatzi Hinam** (חצי חינם) online order, read from its confirmation email, shown line
by line next to **Yochananof**'s price for the same product, with Yochananof's deals marked and a
plain answer to "is it worth splitting the basket?". The lines that are cheaper at Yochananof can be
sent to the Yochananof smart-cart list with one button.

![The comparison card: the order's lines, Hatzi Hinam's price and Yochananof's price for each, the difference, the totals at both shops and the split recommendation. The Yochananof prices in this picture are made up for the demo.](docs/images/card.png)

*The card, drawn from a real order. The Yochananof prices in the picture are invented.*

## בקצרה

- מושך את ההזמנה הנוכחית מחצי חינם **מתוך מייל האישור**. בכל הזמנה ובכל עריכה נשלח מייל עם כל הסל, כך שלא צריך להתחבר לחצי חינם וגם לא להדביק טוקן כל 48 שעות.
- משווה כל שורה למחיר באתר של יוחננוף, מסמן מבצעים ביוחננוף, ואומר אם כדאי לפצל את הקנייה ובכמה זה חוסך.
- כפתור ששולח את המוצרים הזולים יותר ביוחננוף לרשימת הקניות של העגלה החכמה (דרך אינטגרציית [yochananof_ha](https://github.com/saarglobin/yochananof_ha)).

## Why the email

Hatzi Hinam's own API sits behind a CAPTCHA login whose token lasts 48 hours, so anything that
logged in for you would need you to sign in again every two days. The confirmation email needs no
login: Hatzi Hinam sends one for every new order (`אישור הזמנה`) and for every edit of it
(`אישור עריכת הזמנה`), and each carries the whole basket as it now stands, with the price of every
line after Hatzi Hinam's deal and before it. A moved delivery slot (`אישור שינוי מועד אספקה`)
updates the delivery date of the order.

The mailbox is opened **read-only**: nothing is marked as read, moved or deleted.

The email names each product but gives no barcode. Hatzi Hinam's **published price files** fill
that in: the price-transparency law has every large chain publish, per store, every product with its
barcode and every promotion with its terms, and Hatzi Hinam lists them at
[shop.hazi-hinam.co.il/Prices](https://shop.hazi-hinam.co.il/Prices) as plain downloads. The online
shop's files (store 103) are read every 6 hours; their names are the email's names, so each line
gets its barcode, and with it Hatzi Hinam's current deal on it. If the files cannot be read, the
comparison carries on by name, as it would without them.

## What you get

| Entity | What it is |
|---|---|
| `sensor.basket_compare_order_total` | The total the latest email asks for, handling fee included. Attributes: order number, delivery date and window, whether it is still to come, handling fee, Hatzi Hinam's own saving. |
| `sensor.basket_compare_saving_by_splitting` | How much moving the lines that are cheaper at Yochananof would save. Attributes: every line with both prices (`items`), the totals at both shops for the lines that could be compared, counts, and `split_recommended`. |
| `todo.basket_compare_order` | The order as a read-only list; each line's description says what it costs at each shop and where it is cheaper. |

The delivery address and phone numbers in the email are not copied into Home Assistant.

### Sensor attributes (`sensor.basket_compare_saving_by_splitting`)

| Attribute | Meaning |
|---|---|
| `items` | One entry per line: `name`, `manufacturer`, `quantity`, `unit`, `price` (the line at Hatzi Hinam, after its deal), `regular_price`, `barcode` (from Hatzi Hinam's price file, or null), `deal` (Hatzi Hinam's promotion on it: `description`, `min_qty`, `price` for that many, `club_only`; or null), `yochananof` (the matched product: `sku`, `name`, `brand`, `price`, `regular_price`, `on_sale`, `weighed`, `in_stock`, `image_url`, `deal` — the shop's deal label such as "2 יח' ב- 35 ₪", `deal_loyalty_only`, and `deal_count` / `deal_price` when the deal is applied to the price), `yochananof_price` (the same quantity at Yochananof, multi-buy deals included), `difference`, `cheaper` (`hazi_hinam`, `yochananof` or `same`), `match` (`matched`, `uncertain`, `manual`, `ignored`, `none`, `error`), `comparable`, `counted` (whether it is in the totals: comparable and not uncertain), `reason` (`not_found`, `different_units`, `no_price`, `ignored`, `lookup_failed`, or `price_gap` for a likely pack-size mismatch). Not stored in history. |
| `hazi_hinam_compared_total`, `yochananof_compared_total` | The counted lines, at each shop. |
| `split_saving`, `split_threshold`, `split_recommended` | The saving, the threshold set in the options, and whether the saving reaches it. |
| `items_count`, `compared_count`, `uncertain_count`, `unmatched_count` | How much of the basket was compared. |
| `cheaper_at_yochananof_count`, `cheaper_at_hazi_hinam_count`, `yochananof_deals_count` | Counts for the card's filters. |
| `order_number`, `delivery_date`, `delivery_window`, `upcoming`, `order_total`, `handling_fee` | From the email. |
| `prices_checked`, `yochananof_error` | When Yochananof was last asked, and what went wrong if it did not answer at all. |
| `hazi_hinam_files_loaded`, `hazi_hinam_error`, `barcode_count` | When Hatzi Hinam's price files were last read, what went wrong if they could not be, and how many lines got a barcode. |

## Services

| Service | What it does |
|---|---|
| `basket_compare.refresh` | Reads the mailbox and looks every Yochananof price up again now. |
| `basket_compare.set_match` | `item` (the name as in the order) plus `sku` pins a line to that Yochananof product; `ignore: true` leaves it out of the comparison; neither goes back to the automatic match. Kept across restarts. |
| `basket_compare.send_to_yochananof` | Adds lines to the Yochananof smart-cart list through `yochananof.add_item`. `which`: `cheaper` (default), `deals`, or `all`; uncertain matches are never sent. Needs the Yochananof integration set up. Sending twice adds the quantities twice. Returns what was sent. |

## The card

The card registers itself; add it from the dashboard editor as **Basket Compare**, or:

```yaml
type: custom:basket-compare-card
```

| Option | Default | What it does |
|---|---|---|
| `entity` | found automatically | The `saving_by_splitting` sensor, if you have more than one mailbox set up. |
| `title` | `חצי חינם מול יוחננוף` | The heading. |
| `show_unmatched` | `true` | Whether lines with no Yochananof product are listed. |
| `hazi_hinam_search_url` | `https://shop.hazi-hinam.co.il/searchResults/{query}` | Where a line's Hatzi Hinam link goes; `{query}` becomes the barcode of a trusted match, otherwise the product's name. |

Filters: everything, cheaper at Yochananof, on sale at Yochananof, and "to check" (doubtful or
missing matches). The send button is disabled until the Yochananof integration is installed.

On every line, the shop names are links. **חצי חינם ↗** opens Hatzi Hinam's search for the
product: by barcode when the Yochananof match is trusted (the search then shows that one product),
by name otherwise. **יוחננוף ↗** opens the matched product's popup in Yochananof's shop, over a search
for its barcode. That address leans on how the shop's page is built; if it stops opening the popup,
the link still lands on a list with the product in it.

## Installation

1. HACS → ⋮ → Custom repositories → add this repository as an *Integration*, then install
   **Basket Compare** and restart Home Assistant.
2. For Gmail, create an **app password**: Google Account → Security → 2-Step Verification → App
   passwords. (Your normal Google password will not work over IMAP.)
3. Settings → Devices & services → Add integration → **Basket Compare**, and enter the email address and
   the app password. The IMAP server defaults to `imap.gmail.com`; change it for other providers.
4. Optional, for the send button: install [yochananof_ha](https://github.com/saarglobin/yochananof_ha)
   and sign in to Yochananof there.

### Options

| Option | Default | |
|---|---|---|
| Check the mailbox every | 30 min | Prices are looked up again only when the order changes or every 6 hours. |
| Recommend splitting from | ₪30 | A second shop has a cost of its own (another delivery fee, another trip), so the card recommends splitting only above this saving. |
| Folder | `INBOX` | Change it if a filter moves the confirmations elsewhere. |
| Sender | `online@hazi-hinam.co.il` | |

## How the comparison works, and where it is approximate

- **Matching is by barcode where it can be, by name where it cannot.** A line with a barcode from
  Hatzi Hinam's price file is looked up in Yochananof's catalogue by that barcode: the same barcode
  is the same product, so it is *matched* outright. Where Yochananof does not carry that barcode,
  the closest name is shown but only as *uncertain*, since it is by definition another product.
  Lines without a barcode are searched by name and the best candidate is graded: *matched*, *uncertain* (shown in orange on the card, under "to check") or *not found*.
  Sizes must agree, so a 350 g jar is never taken for the 750 g one, nor 3% milk for 1%. A match is
  only *uncertain* when our name gives a pack size the candidate does not (a fat percentage the
  catalogue leaves out does not count), when the candidate is another brand, or when
  its price is more than 2.5 times ours either way (almost always another pack size).
- **Uncertain matches do not count.** They are listed with Yochananof's price, but stay out of the
  totals, the saving and the split recommendation, and are never sent to the Yochananof list.
  `basket_compare.set_match` pins the right product (or confirms this one) and brings the line in.
- **Deals count at both shops.** Hatzi Hinam's line price already includes its deals, "2 for ₪20"
  among them. Yochananof's multi-buy, and some of its sale prices, are not in its price fields but
  in a label ("2 יח' ב- 35 ₪", "במבצע 22.90 ₪"),
  so the label is read and the deal applied to every full set of the ordered quantity: two teas
  at "2 for ₪35" cost ₪35, one costs the single price and shows the deal as a hint. Deals for
  Yochananof's club only are shown but not applied, since being a member is not something this
  side can know.
- **Lines counted differently are not compared.** Hatzi Hinam sells cucumbers by the unit,
  Yochananof by the kilogram; dividing one by the other would invent a saving. Yochananof's own
  unit label is not trusted for this: it says "יח'" on produce priced per kilo, so produce is
  recognised by its short shop code (packaged goods have a barcode) or "במשקל" in the name.
- **The order number arrives last.** The first confirmation and every edit leave it out; the shop
  sends it in a final confirmation about a day before delivery, once the order can no longer
  change. Until then `order_number` is empty.
- **Yochananof's API rejects some networks.** It is the same public catalogue search that
  yochananof_ha uses, and works from a home connection; it refuses cloud servers. If it does not
  answer, the card says so and still shows the order.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install pytest-homeassistant-custom-component ruff
.venv/bin/ruff check . --exclude .venv
.venv/bin/pytest
```

The parser is tested against a real confirmation email with the personal details replaced
(`tests/fixtures/order_confirmation.html`).

The integration's domain is `basket_compare`; its entities start `sensor.basket_compare_` and
`todo.basket_compare_`.

Built with [yochananof_ha](https://github.com/saarglobin/yochananof_ha) as the reference for
Yochananof's API and the shape of the integration. Not affiliated with Hatzi Hinam or Yochananof.
