"""Find the latest Hatzi Hinam order in a mailbox over IMAP.

Blocking (imaplib), so Home Assistant runs it in an executor. The mailbox is opened
read-only and messages are fetched with BODY.PEEK: reading an order must not mark the
household's mail as read, or move it, or touch it in any way they would notice.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from datetime import UTC, datetime
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
import imaplib
import re
import ssl

from .order_parser import Order, parse_order_html

# How many of the shop's newest emails to look through. Each order and each edit sends
# one; a delivery-time change sends one with no basket in it.
_LOOKBACK = 10
# How many to read the headers of first. The server's FROM search is a substring match, so
# it also returns mail that only mentions the shop's address; that must not crowd out the
# real ones before the sender is checked.
_HEADER_LOOKBACK = 50
_TIMEOUT = 30

# An order (אישור הזמנה), an edit of one (אישור עריכת הזמנה), or a new delivery slot
# (אישור שינוי מועד אספקה). Marketing from the same sender has none of these.
_ORDER_SUBJECT_RE = re.compile(r"אישור\s+(הזמנה|עריכת\s+הזמנה|שינוי\s+מועד)")


# Hatzi Hinam sends its order emails through SendGrid, whose own domain signs them, so they
# fail DMARC. What does identify the shop is its SendGrid account: SendGrid writes the
# account's number into the return address, and the receiving server confirms with SPF
# that SendGrid sent it. Another SendGrid customer gets another number.
_SHOP_DOMAIN = "hazi-hinam.co.il"
_SHOP_SENDER_RE = re.compile(
    r'smtp\.mailfrom="?bounces\+17035031-[^@"\\\s;]+@sendgrid\.net"?(?=[\s;]|$)', re.IGNORECASE
)


class MailError(Exception):
    """The mailbox could not be read."""


class UnverifiedOrderError(MailError):
    """There are order emails, but none that the receiving server confirms the shop sent."""


class MailAuthError(MailError):
    """The mailbox refused the username or password."""


@dataclass
class MailSettings:
    server: str
    port: int
    username: str
    password: str
    folder: str
    sender: str


@dataclass
class _Header:
    uid: bytes
    subject: str
    received: datetime | None
    message_id: str | None
    from_shop: bool
    verified: bool


def _connect(settings: MailSettings) -> imaplib.IMAP4_SSL:
    try:
        # Without a context imaplib accepts any certificate, and the password would go to
        # whoever answers. This one checks the certificate and the host name.
        conn = imaplib.IMAP4_SSL(
            settings.server, settings.port, ssl_context=ssl.create_default_context(), timeout=_TIMEOUT
        )
    except (OSError, imaplib.IMAP4.error) as err:
        raise MailError(f"Cannot reach {settings.server}: {err}") from err
    try:
        conn.login(settings.username, settings.password)
    except imaplib.IMAP4.error as err:
        _logout(conn)
        raise MailAuthError(str(err)) from err
    status, _ = conn.select(_quote(settings.folder), readonly=True)
    if status != "OK":
        _logout(conn)
        raise MailError(f"No folder named {settings.folder!r}")
    return conn


def _logout(conn: imaplib.IMAP4_SSL) -> None:
    with contextlib.suppress(OSError, imaplib.IMAP4.error):
        conn.logout()


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def check_mailbox(settings: MailSettings) -> int:
    """Log in and count the shop's emails; raises MailError or MailAuthError."""
    conn = _connect(settings)
    try:
        return len(_sender_uids(conn, settings.sender))
    finally:
        _logout(conn)


def _sender_uids(conn: imaplib.IMAP4_SSL, sender: str) -> list[bytes]:
    status, data = conn.uid("SEARCH", None, "FROM", _quote(sender))
    if status != "OK":
        raise MailError(f"Search failed: {data!r}")
    return data[0].split() if data and data[0] else []


def is_from(msg: EmailMessage, sender: str) -> bool:
    """Whether the email really is from this address (or this domain, if that is what is set).

    Compares the address itself, not the text around it, so a display name that quotes the
    shop's address does not pass. Anyone can write the address itself, though: see
    is_verified for whether the shop really sent it.
    """
    addresses = [address.lower() for _, address in getaddresses([str(h) for h in msg.get_all("From", [])]) if address]
    if len(addresses) != 1:
        return False
    wanted = sender.strip().lower()
    if "@" in wanted.lstrip("@"):
        return addresses[0] == wanted
    domain = addresses[0].rpartition("@")[2]
    return domain == wanted.lstrip("@") or domain.endswith("." + wanted.lstrip("@"))


def is_verified(msg: EmailMessage, sender: str) -> bool:
    """Whether the receiving server confirms that the shop sent this email.

    Only for Hatzi Hinam's own address. Another configured sender, or a server that records
    no verdict, gives nothing to check against, and the address has to do.
    """
    if not sender.strip().lower().endswith(_SHOP_DOMAIN):
        return True
    results = msg.get_all("Authentication-Results", [])
    if not results:
        return True
    # The receiving server puts its own verdict on top; any below it came with the message.
    verdict = str(results[0])
    # The sender chooses part of what is quoted in it. A second copy of a field means that
    # part imitates a verdict, so nothing in it can be trusted.
    if any(
        len(re.findall(field, verdict, re.IGNORECASE)) > 1
        for field in (r"\bspf\s*=", r"smtp\.mailfrom", r"\bdmarc\s*=")
    ):
        return False
    if re.search(r"\bdmarc=pass\b", verdict, re.IGNORECASE):
        return True
    return bool(re.search(r"\bspf=pass\b", verdict, re.IGNORECASE) and _SHOP_SENDER_RE.search(verdict))


def _headers(conn: imaplib.IMAP4_SSL, uids: list[bytes], sender: str) -> list[_Header]:
    status, data = conn.uid(
        "FETCH",
        b",".join(uids).decode(),
        "(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID AUTHENTICATION-RESULTS)])",
    )
    if status != "OK":
        raise MailError(f"Fetch failed: {data!r}")
    headers = []
    for part in data:
        if not isinstance(part, tuple):
            continue
        uid_match = re.search(rb"UID (\d+)", part[0])
        if not uid_match:
            continue
        msg = message_from_bytes(part[1], policy=policy.default)
        try:
            received = parsedate_to_datetime(str(msg["Date"])) if msg["Date"] else None
        except (TypeError, ValueError):
            received = None
        if received is not None and received.tzinfo is None:
            # "-0000" parses as naive; sorting naive against aware would raise.
            received = received.replace(tzinfo=UTC)
        headers.append(
            _Header(
                uid=uid_match.group(1),
                subject=str(msg["Subject"] or ""),
                received=received,
                message_id=str(msg["Message-ID"]) if msg["Message-ID"] else None,
                from_shop=is_from(msg, sender),
                verified=is_verified(msg, sender),
            )
        )
    return headers


def _html_body(conn: imaplib.IMAP4_SSL, uid: bytes) -> str | None:
    status, data = conn.uid("FETCH", uid.decode(), "(BODY.PEEK[])")
    if status != "OK":
        raise MailError(f"Fetch failed: {data!r}")
    for part in data:
        if isinstance(part, tuple):
            msg = message_from_bytes(part[1], policy=policy.default)
            assert isinstance(msg, EmailMessage)
            body = msg.get_body(preferencelist=("html",))
            return body.get_content() if body is not None else None
    return None


def fetch_latest_order(settings: MailSettings) -> Order | None:
    """The basket in the newest email that has one; None if the shop never sent one.

    A newer email without a basket (a moved delivery slot) still updates the delivery
    date and time of the order it belongs to.

    The order number is missing until the order closes: the first confirmation and every
    edit leave it out, and the shop sends it in one last confirmation about a day before
    delivery, once the basket can no longer change. Looking back for it in older mail
    would only find the previous order's.
    """
    conn = _connect(settings)
    try:
        uids = _sender_uids(conn, settings.sender)[-_HEADER_LOOKBACK:]
        if not uids:
            return None
        from_shop = [h for h in _headers(conn, uids, settings.sender) if h.from_shop]
        from_shop.sort(key=lambda h: int(h.uid))
        verified = [h for h in from_shop if h.verified]
        headers = [h for h in verified[-_LOOKBACK:] if _ORDER_SUBJECT_RE.search(h.subject)]
        refused = [int(h.uid) for h in from_shop if not h.verified and _ORDER_SUBJECT_RE.search(h.subject)]
        if refused and not headers:
            raise UnverifiedOrderError("Order emails were found, but none could be verified as sent by the shop")
        headers.sort(key=lambda h: (h.received or datetime.min.replace(tzinfo=UTC), int(h.uid)), reverse=True)

        newer_delivery: Order | None = None
        for header in headers:
            html = _html_body(conn, header.uid)
            if not html:
                continue
            order = parse_order_html(html)
            if not order.items:
                if newer_delivery is None and order.delivery_date:
                    newer_delivery = order
                continue
            order.email_subject = header.subject
            order.email_received = header.received
            order.email_message_id = header.message_id
            order.newer_unverified = any(uid > int(header.uid) for uid in refused)
            if newer_delivery is not None and (
                not newer_delivery.order_number
                or not order.order_number
                or newer_delivery.order_number == order.order_number
            ):
                order.delivery_date = newer_delivery.delivery_date
                order.delivery_window = newer_delivery.delivery_window or order.delivery_window
            return order
        return None
    except (OSError, imaplib.IMAP4.error) as err:
        raise MailError(str(err)) from err
    finally:
        _logout(conn)
