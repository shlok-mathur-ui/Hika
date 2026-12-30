"""Send email from the person's own address, through their own mail provider.

The app-password is the person's own, for their own mailbox. It is kept in the
system's password store, used only to reach their mail server, and never handed
back to the page — the same rule as the AI keys in keys.py. Hika shows every
draft and sends only when the person presses Send; nothing is sent on its own.
"""
from __future__ import annotations

import json
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
from pathlib import Path

SAVED = Path.home() / ".local/share/jarvis/mail.json"

# domain -> (smtp host, port). Port 465 means a TLS socket; 587 means STARTTLS.
PROVIDERS = {
    "gmail.com": ("smtp.gmail.com", 587), "googlemail.com": ("smtp.gmail.com", 587),
    "outlook.com": ("smtp-mail.outlook.com", 587), "hotmail.com": ("smtp-mail.outlook.com", 587),
    "live.com": ("smtp-mail.outlook.com", 587), "msn.com": ("smtp-mail.outlook.com", 587),
    "office365.com": ("smtp.office365.com", 587),
    "yahoo.com": ("smtp.mail.yahoo.com", 587), "ymail.com": ("smtp.mail.yahoo.com", 587),
    "icloud.com": ("smtp.mail.me.com", 587), "me.com": ("smtp.mail.me.com", 587),
    "mac.com": ("smtp.mail.me.com", 587), "aol.com": ("smtp.aol.com", 587),
    "zoho.com": ("smtp.zoho.com", 587), "gmx.com": ("mail.gmx.com", 587),
    "yandex.com": ("smtp.yandex.com", 587), "fastmail.com": ("smtp.fastmail.com", 465),
    "proton.me": ("127.0.0.1", 1025), "protonmail.com": ("127.0.0.1", 1025),
}
LONGEST = 25_000


class MailError(Exception):
    """A problem worth showing to the person, in plain words."""


# ---- where the password is (same store as keys.py) --------------------------

def _store():
    try:
        import gi
        gi.require_version("Secret", "1")
        from gi.repository import Secret
    except (ImportError, ValueError) as e:
        raise MailError("This computer has no password store to keep the password in.") from e
    return Secret, Secret.Schema.new("local.hika.mail", Secret.SchemaFlags.NONE,
                                     {"for": Secret.SchemaAttributeType.STRING})


def _password() -> str:
    try:
        Secret, schema = _store()
        return Secret.password_lookup_sync(schema, {"for": "smtp"}, None) or ""
    except Exception:          # locked, missing or refused: the same as not set up
        return ""


def _keep(password: str) -> None:
    Secret, schema = _store()
    try:
        if password:
            Secret.password_store_sync(schema, {"for": "smtp"}, Secret.COLLECTION_DEFAULT,
                                       "Hika: email app-password", password, None)
        else:
            Secret.password_clear_sync(schema, {"for": "smtp"}, None)
    except Exception as e:
        raise MailError("The password store didn't accept the change.") from e


# ---- the account the person set up ------------------------------------------

def _load() -> dict:
    try:
        raw = json.loads(SAVED.read_text())
        return {"address": str(raw["address"]), "name": str(raw.get("name", "")),
                "host": str(raw["host"]), "port": int(raw["port"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _server(address: str, host: str) -> tuple[str, int]:
    domain = address.rsplit("@", 1)[-1].lower()
    if host:
        where = host.strip()
        found = re.fullmatch(r"(?:(.+):(\d{1,5}))|(.+)", where)
        return (found[1], int(found[2])) if found[1] else (found[3], 587)
    if domain in PROVIDERS:
        return PROVIDERS[domain]
    return ("smtp." + domain, 587)       # a reasonable guess, changeable in Settings


def ready() -> bool:
    """True when an account is set up and its password can be read."""
    return bool(_load() and _password())


def state() -> dict:
    """What the page may know: never the password."""
    now = _load()
    return {"ready": bool(now) and bool(_password()),
            "address": now.get("address", ""), "name": now.get("name", "")}


# ---- setting it up ----------------------------------------------------------

def _connect(host: str, port: int, timeout: float = 20) -> smtplib.SMTP:
    context = ssl.create_default_context()
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=timeout, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=timeout)
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
        return server
    except (OSError, smtplib.SMTPException) as e:
        raise MailError(f"Can't reach the mail server ({host}). Check the address, "
                        "or set the server by hand in Settings.") from e


def _login(server: smtplib.SMTP, address: str, password: str) -> None:
    try:
        server.login(address, password)
    except smtplib.SMTPAuthenticationError as e:
        gmail = "gmail" in address.lower() or "google" in address.lower()
        raise MailError(
            "Your mail provider didn't accept that. Use an app-password, not your normal password"
            + (" — turn on 2-Step Verification in your Google account, then make one under "
               "App passwords and paste it here." if gmail else
               ". Make one in your email account's security settings and paste it here.")) from e
    except smtplib.SMTPException as e:
        raise MailError("The mail server refused the sign-in. Try again in a minute.") from e


def save(address, password, name="", host="") -> dict:
    """Checks the account by signing in, keeps the password, remembers the rest."""
    address = address.strip() if isinstance(address, str) else ""
    password = password if isinstance(password, str) else ""
    name = name.strip()[:60] if isinstance(name, str) else ""
    host = host.strip() if isinstance(host, str) else ""
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address):
        raise MailError("That isn't an email address. It looks like you@example.com.")
    if len(password.strip()) < 4:
        raise MailError("Paste your email app-password to set it up.")
    where, port = _server(address, host)
    server = _connect(where, port)
    try:
        _login(server, address, password.strip())
    finally:
        try:
            server.quit()
        except smtplib.SMTPException:
            pass
    _keep(password.strip())
    SAVED.parent.mkdir(parents=True, exist_ok=True)
    SAVED.write_text(json.dumps({"address": address, "name": name, "host": where, "port": port}, indent=2))
    return state()


def remove() -> dict:
    _keep("")
    try:
        SAVED.unlink()
    except OSError:
        pass
    return state()


# ---- sending ----------------------------------------------------------------

def _hang_up(server) -> None:
    try:
        server.quit()
    except smtplib.SMTPException:
        pass


def send(to: str, subject: str, body: str) -> None:
    """Send one plain-text email. Raises MailError with plain words on any problem."""
    now = _load()
    password = _password()
    if not now or not password:
        raise MailError("Set up your email in Settings first, then I can send it for you.")
    to = (parseaddr(to or "")[1] or "").strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", to):
        raise MailError("I need a real email address to send to.")
    flat = lambda text: re.sub(r"[\r\n]+", " ", text or "").strip()   # headers stay on one line
    note = EmailMessage()
    note["From"] = formataddr((flat(now["name"]) or None, now["address"]))
    note["To"] = to
    note["Subject"] = flat(subject)[:200] or "(no subject)"
    note.set_content((body or "").strip()[:LONGEST] or " ")
    server = _connect(now["host"], now["port"], timeout=30)
    try:
        _login(server, now["address"], password)       # a failure here is before the send: nothing left
    except MailError:
        _hang_up(server)
        raise
    try:
        server.send_message(note)
    except smtplib.SMTPRecipientsRefused as e:          # refused at the recipient step, before the body
        _hang_up(server)
        raise MailError(f"The mail server wouldn't deliver to {to}. Check the address.") from e
    except (OSError, smtplib.SMTPException) as e:        # the handover had begun; it may already be out
        _hang_up(server)
        raise MailError("The connection dropped while sending. It may already have been sent — "
                        "check your Sent folder before trying again.") from e
    _hang_up(server)
