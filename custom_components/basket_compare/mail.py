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
from email.utils import parsedate_to_datetime
import imaplib
import re

from .order_parser import Order, parse_order_html

# How many of the shop's newest emails to look through. Each order and each edit sends
# one; a delivery-time change sends one with no basket in it.
_LOOKBACK = 10
_TIMEOUT = 30

# An order (אישור הזמנה), an edit of one (אישור עריכת הזמנה), or a new delivery slot
# (אישור שינוי מועד אספקה). Marketing from the same sender has none of these.
_ORDER_SUBJECT_RE = re.compile(r"אישור\s+(הזמנה|עריכת\s+הזמנה|שינוי\s+מועד)")


class MailError(Exception):
    """The mailbox could not be read."""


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


def _connect(settings: MailSettings) -> imaplib.IMAP4_SSL:
    try:
        conn = imaplib.IMAP4_SSL(settings.server, settings.port, timeout=_TIMEOUT)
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


def _headers(conn: imaplib.IMAP4_SSL, uids: list[bytes]) -> list[_Header]:
    status, data = conn.uid(
        "FETCH",
        b",".join(uids).decode(),
        "(UID BODY.PEEK[HEADER.FIELDS (SUBJECT DATE MESSAGE-ID)])",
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


def _order_number_before(conn: imaplib.IMAP4_SSL, older: list[_Header]) -> str | None:
    """The number of the order an edit belongs to.

    An edit email (אישור עריכת הזמנה) leaves the order number out; the original
    confirmation (אישור הזמנה) has it, so the nearest older one gives it back.
    """
    for header in older:
        if "עריכת" in header.subject or "שינוי" in header.subject:
            continue
        html = _html_body(conn, header.uid)
        return parse_order_html(html).order_number if html else None
    return None


def fetch_latest_order(settings: MailSettings) -> Order | None:
    """The basket in the newest email that has one; None if the shop never sent one.

    A newer email without a basket (a moved delivery slot) still updates the delivery
    date and time of the order it belongs to.
    """
    conn = _connect(settings)
    try:
        uids = _sender_uids(conn, settings.sender)[-_LOOKBACK:]
        if not uids:
            return None
        headers = [h for h in _headers(conn, uids) if _ORDER_SUBJECT_RE.search(h.subject)]
        headers.sort(key=lambda h: (h.received or datetime.min.replace(tzinfo=UTC), int(h.uid)), reverse=True)

        newer_delivery: Order | None = None
        for index, header in enumerate(headers):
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
            if newer_delivery is not None and (
                not newer_delivery.order_number
                or not order.order_number
                or newer_delivery.order_number == order.order_number
            ):
                order.delivery_date = newer_delivery.delivery_date
                order.delivery_window = newer_delivery.delivery_window or order.delivery_window
            if not order.order_number:
                order.order_number = _order_number_before(conn, headers[index + 1 :])
            return order
        return None
    except (OSError, imaplib.IMAP4.error) as err:
        raise MailError(str(err)) from err
    finally:
        _logout(conn)
