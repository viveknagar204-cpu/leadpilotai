"""SMTP sender. Credentials come from the org's encrypted integration; nothing is sent without them."""
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

_SMTP_FACTORY = None  # tests inject a fake; production uses smtplib


class EmailError(Exception):
    pass


def _connect(creds: dict):
    host, port = creds.get("host"), int(creds.get("port") or 587)
    if not host:
        raise EmailError("SMTP host is missing.")
    if _SMTP_FACTORY:
        return _SMTP_FACTORY(host, port)
    ctx = ssl.create_default_context()
    if port == 465:
        return smtplib.SMTP_SSL(host, port, timeout=20, context=ctx)
    srv = smtplib.SMTP(host, port, timeout=20)
    srv.starttls(context=ctx)  # never send credentials in clear text
    return srv


def test_smtp(creds: dict) -> tuple[bool, str | None]:
    try:
        srv = _connect(creds)
        try:
            if creds.get("username"):
                srv.login(creds["username"], creds.get("password", ""))
            srv.noop()
        finally:
            srv.quit()
        if not creds.get("from_email"):
            return False, "From address is missing."
        return True, None
    except (smtplib.SMTPException, OSError, EmailError) as exc:
        return False, f"{exc.__class__.__name__}: {exc}"[:300]


def send_email(creds: dict, to: str, subject: str, body: str, unsubscribe_url: str) -> str:
    msg = EmailMessage()
    msg["From"] = formataddr((creds.get("from_name") or "", creds["from_email"]))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=creds["from_email"].split("@")[-1])
    msg["List-Unsubscribe"] = f"<{unsubscribe_url}>"
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg.set_content(body)
    try:
        srv = _connect(creds)
        try:
            if creds.get("username"):
                srv.login(creds["username"], creds.get("password", ""))
            srv.send_message(msg)
        finally:
            srv.quit()
    except (smtplib.SMTPException, OSError) as exc:
        raise EmailError(f"{exc.__class__.__name__}: {exc}"[:300])
    return msg["Message-ID"]
