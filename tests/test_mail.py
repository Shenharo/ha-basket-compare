"""Finding the order in a mailbox, against a fake IMAP server."""

from email.message import EmailMessage
from pathlib import Path
import ssl
from unittest.mock import patch

import pytest

from custom_components.basket_compare import mail
from custom_components.basket_compare.mail import MailAuthError, MailSettings, fetch_latest_order

ORDER_HTML = (Path(__file__).parent / "fixtures" / "order_confirmation.html").read_text(encoding="utf-8")
EDIT_HTML = """<table>
  <tr><td>תאריך אספקה</td><td>18/03/2026</td></tr>
  <tr><th>פריט</th><th>יצרן</th><th>כמות</th><th>מידה</th><th>מחיר</th></tr>
  <tr><td>חומוס</td><td>צבר</td><td>1.00</td><td>יח'</td><td>12.50</td></tr>
</table>"""
MOVED_HTML = """<table>
  <tr><td>תאריך אספקה</td><td>21/03/2026</td></tr>
  <tr><td>שעת אספקה</td><td>08:00 ל- 10:00</td></tr>
</table>"""

SETTINGS = MailSettings("imap.example", 993, "me@example.com", "pw", "INBOX", "online@hazi-hinam.co.il")


# What Gmail writes on the shop's real emails, with a made-up recipient.
REAL = (
    "mx.google.com; dkim=pass header.i=@sendgrid.net header.s=smtpapi header.b=abc; "
    "spf=pass (google.com: domain of bounces+17035031-13f5-me=example.com@sendgrid.net designates 192.0.2.1 "
    'as permitted sender) smtp.mailfrom="bounces+17035031-13f5-me=example.com@sendgrid.net"; '
    "dmarc=fail (p=NONE sp=NONE dis=NONE) header.from=hazi-hinam.co.il"
)


def message(subject, date, html, msg_id, sender="online@hazi-hinam.co.il", auth=(REAL,)):
    msg = EmailMessage()
    for result in auth:
        msg["Authentication-Results"] = result
    msg["From"] = sender
    msg["Subject"] = subject
    msg["Date"] = date
    msg["Message-ID"] = msg_id
    msg.set_content("text version")
    msg.add_alternative(html, subtype="html")
    return msg.as_bytes()


class FakeImap:
    """Answers the handful of commands mail.py sends, and remembers them."""

    def __init__(self, messages, password="pw"):
        self.messages = messages  # uid -> bytes
        self.password = password
        self.commands = []
        self.readonly = None

    def __call__(self, host, port, ssl_context=None, timeout=None):
        self.ssl_context = ssl_context
        return self

    def login(self, user, password):
        if password != self.password:
            raise mail.imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        return "OK", [b""]

    def select(self, folder, readonly=False):
        self.readonly = readonly
        return "OK", [b"1"]

    def uid(self, command, *args):
        self.commands.append((command, args))
        if command == "SEARCH":
            return "OK", [b" ".join(str(u).encode() for u in sorted(self.messages))]
        uids, what = args
        out = []
        for uid in uids.split(","):
            raw = self.messages[int(uid)]
            if "HEADER.FIELDS" in what:
                raw = raw.split(b"\n\n", 1)[0] + b"\n\n"
            out.append((f"{uid} (UID {uid} BODY[] {{{len(raw)}}}".encode(), raw))
            out.append(b")")
        return "OK", out

    def logout(self):
        return "BYE", []


def run(messages, **kwargs):
    fake = FakeImap(messages, **kwargs)
    with patch.object(mail.imaplib, "IMAP4_SSL", fake):
        return fetch_latest_order(SETTINGS), fake


def test_the_newest_basket_wins_and_mail_is_left_unread():
    order, fake = run(
        {
            1: message(
                "אישור הזמנה - חצי חינם אונליין 8509581", "Mon, 16 Mar 2026 17:01:50 +0000", ORDER_HTML, "<a@x>"
            ),
            2: message("אישור עריכת הזמנה – חצי חינם אונליין", "Tue, 17 Mar 2026 09:00:00 +0000", EDIT_HTML, "<b@x>"),
        }
    )
    assert [i.name for i in order.items] == ["חומוס"]
    assert order.email_message_id == "<b@x>"
    # An edit never carries the number, and the numbered email before it closed an earlier
    # order: borrowing its number would label this basket with the wrong one.
    assert order.order_number is None
    assert fake.readonly is True
    fetches = [args[1] for cmd, args in fake.commands if cmd == "FETCH"]
    assert fetches and all("PEEK" in what for what in fetches)


def test_marketing_from_the_same_sender_is_skipped():
    order, _ = run(
        {
            1: message(
                "אישור הזמנה - חצי חינם אונליין 8509581", "Mon, 16 Mar 2026 17:01:50 +0000", ORDER_HTML, "<a@x>"
            ),
            2: message("מבצעי השבוע בחצי חינם!", "Tue, 17 Mar 2026 09:00:00 +0000", EDIT_HTML, "<promo@x>"),
        }
    )
    assert order.order_number == "8509581"
    assert len(order.items) == 49


def test_a_newer_delivery_slot_moves_the_order():
    order, _ = run(
        {
            1: message(
                "אישור הזמנה - חצי חינם אונליין 8509581", "Mon, 16 Mar 2026 17:01:50 +0000", ORDER_HTML, "<a@x>"
            ),
            2: message(
                "אישור שינוי מועד אספקה – חצי חינם אונליין", "Tue, 17 Mar 2026 09:00:00 +0000", MOVED_HTML, "<c@x>"
            ),
        }
    )
    assert len(order.items) == 49
    assert order.delivery_date.isoformat() == "2026-03-21"
    assert order.delivery_window == "08:00–10:00"


def test_no_email_from_the_shop_is_no_order():
    order, _ = run({})
    assert order is None


def test_a_refused_password_is_an_auth_error():
    with pytest.raises(MailAuthError):
        run({}, password="other")


def test_subjects_recognised():
    for subject in (
        "אישור הזמנה - חצי חינם אונליין 8509581",
        "אישור עריכת הזמנה – חצי חינם אונליין",
        "אישור שינוי מועד אספקה – חצי חינם אונליין",
    ):
        assert mail._ORDER_SUBJECT_RE.search(subject)
    assert not mail._ORDER_SUBJECT_RE.search("מבצעי השבוע")


ORDER = ("אישור הזמנה - חצי חינם אונליין 8509581", "Mon, 16 Mar 2026 17:01:50 +0000", ORDER_HTML, "<a@x>")
FAKE = ("אישור עריכת הזמנה – חצי חינם אונליין", "Tue, 17 Mar 2026 09:00:00 +0000", EDIT_HTML, "<fake@x>")


def test_the_mail_servers_certificate_is_checked():
    _, fake = run({})
    assert fake.ssl_context.verify_mode is ssl.CERT_REQUIRED
    assert fake.ssl_context.check_hostname is True


@pytest.mark.parametrize(
    "sender",
    [
        '"online@hazi-hinam.co.il" <someone@evil.example>',
        "online@hazi-hinam.co.il.evil.example",
        "xonline@hazi-hinam.co.il",
        "online@hazi-hinam.co.il, someone@evil.example",
    ],
)
def test_an_email_that_only_mentions_the_shop_is_ignored(sender):
    order, _ = run({1: message(*ORDER), 2: message(*FAKE, sender=sender)})
    assert order.email_message_id == "<a@x>"


def test_a_display_name_around_the_real_address_is_fine():
    order, _ = run({1: message(*ORDER, sender="חצי חינם <Online@Hazi-Hinam.co.il>")})
    assert order.email_message_id == "<a@x>"


EVIL = "smtp.mailfrom=x@evil.example; dmarc=fail header.from=hazi-hinam.co.il"


@pytest.mark.parametrize(
    "auth",
    [
        # The shop's address, sent from somewhere else.
        [f"mx.google.com; spf=pass {EVIL}"],
        [f"mx.google.com; spf=softfail {EVIL}"],
        # Another SendGrid customer.
        [REAL.replace("17035031", "99999999")],
        # The right return address, but not from SendGrid's servers.
        [REAL.replace("spf=pass", "spf=softfail")],
        # A forged verdict below the server's own.
        [f"mx.google.com; spf=pass {EVIL}", REAL],
        # A return address that imitates a verdict.
        [
            'mx.google.com; spf=pass (domain of "x; spf=pass smtp.mailfrom=bounces+17035031-a@sendgrid.net ;"'
            "@evil.example) "
            f"{EVIL}"
        ],
        ['mx.google.com; spf=pass smtp.mailfrom="bounces+17035031-a@sendgrid.net"@evil.example; dmarc=fail'],
        ["mx.google.com; spf=pass smtp.mailfrom=bounces+17035031-a@sendgrid.net.evil.example; dmarc=fail"],
    ],
)
def test_a_forged_order_is_refused_and_reported(auth):
    order, _ = run({1: message(*ORDER), 2: message(*FAKE, auth=auth)})
    assert order.email_message_id == "<a@x>"
    assert order.newer_unverified is True


def test_only_unverified_orders_is_an_error_and_not_an_empty_basket():
    with pytest.raises(mail.UnverifiedOrderError):
        run({1: message(*ORDER, auth=[f"mx.google.com; spf=pass {EVIL}"])})


def test_an_older_refused_email_is_not_reported_again():
    order, _ = run({1: message(*FAKE, auth=[f"mx.google.com; spf=pass {EVIL}"]), 2: message(*ORDER)})
    assert order.newer_unverified is False


def test_dmarc_pass_or_no_verdict_is_accepted():
    for auth in (["mx.google.com; spf=pass smtp.mailfrom=a@hazi-hinam.co.il; dmarc=pass"], []):
        order, _ = run({1: message(*ORDER, auth=auth)})
        assert order.email_message_id == "<a@x>"


def test_mail_that_only_mentions_the_shop_does_not_crowd_out_the_order():
    messages = {1: message(*ORDER)}
    messages |= {n: message(*FAKE, sender='"online@hazi-hinam.co.il" <x@evil.example>') for n in range(2, 32)}
    order, _ = run(messages)
    assert order.email_message_id == "<a@x>"


def test_a_domain_can_be_the_sender_setting():
    msg = EmailMessage()
    msg["From"] = "orders@mail.hazi-hinam.co.il"
    assert mail.is_from(msg, "hazi-hinam.co.il")
    assert not mail.is_from(msg, "inam.co.il")
