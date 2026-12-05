# Changelog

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
