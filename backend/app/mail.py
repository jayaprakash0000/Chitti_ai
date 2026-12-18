"""SMTP sending and read-only IMAP access for one server-configured mailbox."""
import asyncio
import email
import imaplib
import smtplib
from email import policy
from email.message import EmailMessage

from .config import env


class MailError(Exception):
    pass


def smtp_configured() -> bool:
    return bool(env("SMTP_HOST") and env("SMTP_FROM"))


def imap_configured() -> bool:
    return bool(env("IMAP_HOST") and env("IMAP_USER") and env("IMAP_PASSWORD"))


def allowed(address: str) -> bool:
    """The mailbox is shared by the server, so only listed accounts may use it."""
    return address.lower() in {e.strip().lower() for e in env("EMAIL_ALLOWED_USERS").split(",") if e.strip()}


async def send(to: str, subject: str, body: str):
    def deliver():
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = env("SMTP_FROM"), to, subject
        msg.set_content(body)
        with smtplib.SMTP(env("SMTP_HOST"), int(env("SMTP_PORT", "587")), timeout=30) as s:
            s.starttls()
            if env("SMTP_USER"):
                s.login(env("SMTP_USER"), env("SMTP_PASSWORD"))
            s.send_message(msg)

    try:
        await asyncio.to_thread(deliver)
    except (OSError, smtplib.SMTPException, ValueError) as e:
        raise MailError(f"The mail server rejected the message ({type(e).__name__}).") from e


async def inbox(search: str = "", limit: int = 8) -> list[dict]:
    def fetch():
        with imaplib.IMAP4_SSL(env("IMAP_HOST"), int(env("IMAP_PORT", "993")), timeout=30) as box:
            box.login(env("IMAP_USER"), env("IMAP_PASSWORD"))
            box.select("INBOX", readonly=True)
            word = search.replace('"', "").replace("\r", " ").replace("\n", " ").strip()[:80]
            if word:
                box.literal = word.encode()  # sent as a literal, so it cannot inject IMAP commands
                _, data = box.search("UTF-8", "TEXT")
            else:
                _, data = box.search(None, "ALL")
            out = []
            for number in reversed(data[0].split()[-limit:]):
                _, parts = box.fetch(number, "(BODY.PEEK[]<0.30000>)")
                msg = email.message_from_bytes(parts[0][1], policy=policy.default)
                body = msg.get_body(preferencelist=("plain",))
                try:
                    text = body.get_content() if body else "(no plain-text body)"
                except (LookupError, ValueError):
                    text = "(could not decode)"
                out.append({"from": str(msg["from"]), "subject": str(msg["subject"]), "date": str(msg["date"]),
                            "text": text[:2000]})
            return out

    try:
        return await asyncio.to_thread(fetch)
    except (OSError, imaplib.IMAP4.error, IndexError) as e:
        raise MailError(f"Could not read the mailbox ({type(e).__name__}).") from e
