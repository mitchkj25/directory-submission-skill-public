"""Optional IMAP poll for a confirmation code or link. Stdlib only."""

from __future__ import annotations

import email
import imaplib
import re
import time
from dataclasses import dataclass
from email.message import Message
from urllib.parse import parse_qs, unquote, urlparse


@dataclass
class ImapConfig:
    host: str = ""
    user: str = ""
    password: str = ""
    folder: str = "INBOX"
    minutes: int = 2

    @property
    def enabled(self) -> bool:
        return bool(self.host and self.user and self.password)


def config_from_env(env: dict[str, str]) -> ImapConfig:
    raw_minutes = (env.get("IMAP_POLL_MINUTES") or "2").strip() or "2"
    try:
        minutes = max(0, int(raw_minutes))
    except ValueError:
        minutes = 2
    return ImapConfig(
        host=(env.get("IMAP_HOST") or "").strip(),
        user=(env.get("IMAP_USER") or "").strip(),
        password=env.get("IMAP_PASSWORD") or "",
        folder=(env.get("IMAP_FOLDER") or "INBOX").strip() or "INBOX",
        minutes=minutes,
    )


_RECEIPT_CUES = (
    "your submission is in",
    "submission received",
    "successfully received",
    "thanks for submitting",
)


_AUTH_HOSTS = ("supabase.co",)


def _host(url: str) -> str:
    return urlparse(url or "").netloc.lower().removeprefix("www.")


def _host_matches(host: str, domain: str) -> bool:
    site = (domain or "").lower().removeprefix("www.")
    return bool(site) and (host == site or host.endswith("." + site))


def link_for_domain(url: str, domain: str) -> bool:
    """A same-domain link, or an auth-host link that redirects back to that domain."""
    host = _host(url)
    if _host_matches(host, domain):
        return True
    if not any(host == auth or host.endswith("." + auth) for auth in _AUTH_HOSTS):
        return False
    query = parse_qs(urlparse(url).query)
    for key in ("redirect_to", "next", "redirect"):
        for value in query.get(key, []):
            if _host_matches(_host(unquote(value)), domain):
                return True
    return False


def extract_signals(body: str, domain: str) -> dict[str, str]:
    """Pull a code, a confirmation link, or a submission receipt out of a message body."""
    link = ""
    for match in re.finditer(r"https?://[^\s<>\"]+", body or ""):
        url = match.group(0).rstrip(").,;")
        if link_for_domain(url, domain):
            link = url
            break
    code = ""
    code_match = re.search(r"(?:code|pin|otp)[:\s]+(\d{4,8})", body or "", re.I)
    if code_match:
        code = code_match.group(1)
    lowered = (body or "").lower()
    received = "yes" if any(cue in lowered for cue in _RECEIPT_CUES) else ""
    return {"link": link, "code": code, "received": received}


def _body_text(message: Message) -> str:
    chunks: list[str] = []
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain":
                payload = part.get_payload(decode=True) or b""
                chunks.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
    else:
        payload = message.get_payload(decode=True) or b""
        chunks.append(payload.decode(message.get_content_charset() or "utf-8", errors="replace"))
    return "\n".join(chunks)


def search_messages(config: ImapConfig, domain: str, *, connection) -> dict[str, str]:
    connection.select(config.folder)
    status, data = connection.search(None, "ALL")
    if status != "OK" or not data or not data[0]:
        return {"link": "", "code": "", "received": ""}
    ids = data[0].split()[-15:]
    for msg_id in reversed(ids):
        status, fetched = connection.fetch(msg_id, "(RFC822)")
        if status != "OK" or not fetched or not fetched[0]:
            continue
        raw = fetched[0][1]
        if not isinstance(raw, (bytes, bytearray)):
            continue
        message = email.message_from_bytes(raw)
        body = _body_text(message)
        subject = str(message.get("Subject") or "")
        blob = subject + "\n" + body
        if domain.lower().removeprefix("www.") not in blob.lower():
            continue
        found = extract_signals(blob, domain)
        if found["link"] or found["code"] or found.get("received"):
            return found
    return {"link": "", "code": "", "received": ""}


def poll_confirmation(config: ImapConfig, domain: str, *, connect=None, sleeper=None) -> dict[str, str]:
    """Poll until a code or link appears, or the time box ends.

    `connect` defaults to imaplib.IMAP4_SSL. Tests pass a fake.
    """
    empty = {"link": "", "code": "", "received": ""}
    if not config.enabled or not domain:
        return empty
    opener = connect or (lambda: imaplib.IMAP4_SSL(config.host))
    pause = sleeper or time.sleep
    deadline = time.time() + config.minutes * 60
    while True:
        connection = opener()
        try:
            if hasattr(connection, "login"):
                connection.login(config.user, config.password)
            found = search_messages(config, domain, connection=connection)
        finally:
            if hasattr(connection, "logout"):
                connection.logout()
        if found["link"] or found["code"] or found.get("received"):
            return found
        if time.time() >= deadline:
            return empty
        pause(10)
