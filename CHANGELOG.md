# Changelog

## [v0.2.3]

- An order email counts only if the mail server confirms that Hatzi Hinam sent it. The shop's address alone,
  which anyone can write, is no longer enough. A refused order email is reported under Repairs.

## [v0.2.2]

- Orders are read again: the shop's own emails fail DMARC, so that check, new in v0.2.1, rejected them all.
  The sender's address must still be exactly the shop's.

## [v0.2.1]

Security fixes:

- The connection to the mailbox now checks the mail server's certificate. Before, anyone able to sit
  between Home Assistant and the server could have read the app password.
- An order is only read from an email whose sender address is exactly the shop's. A sender *name* that
  quotes the address no longer passes, and neither does an email that failed DMARC.
- Limits on the size of an order and of the shop's price files, so a hostile or broken one cannot stall
  or crash the update.

## [v0.2.0]

- Each line now gets its barcode from Hatzi Hinam's published price files (the ones the price
  transparency law requires), and is matched to Yochananof by that barcode. The same barcode is the
  same product, so these lines are no longer guessed from the name, and the 25-bag tea can no longer
  stand in for the 50-bag one. Where Yochananof does not carry the barcode, the closest name is
  shown marked for checking.
- Hatzi Hinam's deals on the lines you ordered are now shown with their terms ("תה ירוק ויסוצקי 2
  ב-42"), from the same files. Its price in the comparison already included them.

- Every line on the card now links to both shops. Hatzi Hinam opens its search for the product,
  by barcode when the match is trusted, so the product is the one result. Yochananof opens the
  matched product in its shop.
- Yochananof's multi-buy deals ("2 יח' ב- 35 ₪"), and sale prices it shows only on the label
  ("במבצע 22.90 ₪"), are now read and applied to the quantity you
  ordered, so the comparison, the totals and the saving count them. The card labels them, and the
  "deals at Yochananof" filter and the `deals` choice of `send_to_yochananof` include them. Deals
  for Yochananof's club only are labelled but not counted.
- Fewer correct matches are marked for checking: a fat percentage that Yochananof leaves out of the
  name ("נפוליאון 25%") no longer marks an otherwise good match for checking, and Yochananof's "מחיר בפיקוח ממשלתי"
  suffix no longer drags milk below the line, and a name written with ו in front ("ולואיזה") now
  meets the same word without it, which had picked the 25-bag tea over the 50-bag one ordered.
  3% and 1% milk are still told apart.
- The order number is no longer borrowed from older email. It was wrong: the shop only sends the
  number in its final confirmation, about a day before delivery, so until then it stays empty
  rather than showing the previous order's.

## [v0.1.1]

Fixes from the first real basket:

- Fruit and vegetables are no longer compared unit against kilo. Yochananof prices produce per
  kilogram even where it says "יח'", which made ten cucumbers look like ₪69 there.
- A match that only reads right is now marked for checking rather than trusted: when our name
  gives a size the Yochananof product does not, when it is another brand, or when its price is
  far off ours (usually another pack size).
- Matches marked for checking are shown with their price but no longer count towards the totals,
  the saving or the split recommendation, and are never sent to the Yochananof list. Fix one
  with `basket_compare.set_match` to bring it in.
- An edited order now shows its order number, taken from the original confirmation.

## [v0.1.0]

First release.

- Reads your current Hatzi Hinam order from its confirmation email: every order and every edit sends
  the whole basket, so there is nothing to sign in to and no token to renew. The mailbox is read-only;
  nothing is marked as read.
- Compares every line with Yochananof's price for the same product, marks Yochananof's deals, and
  recommends splitting the basket only when the saving is worth a second shop (₪30 by default, in the
  options).
- A card, a read-only to-do list of the order, and a button that sends the lines cheaper at
  Yochananof to the Yochananof smart-cart list (needs the Yochananof integration).
- For Gmail you need an app password (Google Account → Security → 2-Step Verification → App passwords).
