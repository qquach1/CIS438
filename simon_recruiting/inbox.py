"""Where the tracker's emails come from: the demo inbox, a real mailbox over IMAP, or a pasted email.

Every source produces the same plain dicts: id, received (ISO time), sender, subject, body.

Applying almost anywhere (LinkedIn Easy Apply, Indeed, Greenhouse, Lever, Workday, a company's own
site) sends a confirmation email, and every later step (assessment, interview, offer, rejection)
arrives by email too. So reading the inbox is enough to track applications without typing them in.
"""
import email
import hashlib
import imaplib
import json
import re
from datetime import datetime, timedelta, timezone
from email.policy import default as default_policy
from email.utils import parsedate_to_datetime

from config import DEMO_INBOX_FILE
from jobs import plain_text

# A cheap first pass before any AI: does this email look like it's about a job application at all?
JOB_HINTS = re.compile(
    r"appl(y|ied|ying|ication)|candida(te|cy)|interview|assessment|hirevue|codesignal|offer|recruit|talent"
    r"|hiring|position|your (resume|profile)|next steps|greenhouse|lever\.co|workday|icims|ashby|smartrecruiters"
    r"|taleo|successfactors|jobvite|linkedin|indeed", re.I)

IMAP_HOSTS = {"gmail.com": "imap.gmail.com", "googlemail.com": "imap.gmail.com", "outlook.com": "outlook.office365.com",
              "hotmail.com": "outlook.office365.com", "live.com": "outlook.office365.com",
              "yahoo.com": "imap.mail.yahoo.com", "icloud.com": "imap.mail.me.com", "me.com": "imap.mail.me.com"}
GMAIL_QUERY = ('newer_than:{days}d (subject:(application OR applying OR applied OR candidacy OR interview OR '
               'assessment OR offer OR "next steps" OR "your application") OR from:(greenhouse OR lever OR '
               'myworkday OR workday OR icims OR ashbyhq OR smartrecruiters OR jobvite OR taleo OR linkedin OR indeed))')


def looks_job_related(message: dict) -> bool:
    return bool(JOB_HINTS.search(f"{message['sender']} {message['subject']} {message['body'][:2000]}"))


# ---------------------------------------------------------------- demo inbox

def demo_inbox() -> list[dict]:
    """Sample application emails from a made-up Simon MBA student's recruiting season.

    Dates are relative to today, so the demo always looks current. Emails marked "live" haven't arrived yet:
    the tracker page delivers them one at a time ("Simulate new mail") to show the automatic sync.
    """
    now = datetime.now(timezone.utc).replace(microsecond=0)
    messages = []
    for item in json.loads(DEMO_INBOX_FILE.read_text(encoding="utf-8")):
        received = now - timedelta(days=item.get("days_ago", 0), hours=item.get("hours_ago", 0))
        messages.append({"id": item["id"], "received": received.isoformat(), "sender": item["sender"],
                         "subject": item["subject"], "body": item["body"].strip(), "live": item.get("live", False)})
    return sorted(messages, key=lambda m: (m["live"], m["received"]))


# ---------------------------------------------------------------- real inbox (IMAP)

def imap_host_for(address: str) -> str:
    domain = address.rsplit("@", 1)[-1].lower()
    return IMAP_HOSTS.get(domain, f"imap.{domain}")


def fetch_imap(address: str, password: str, host: str = "", days: int = 60, limit: int = 150) -> list[dict]:
    """Recent job-related emails from a mailbox, read-only (nothing is marked as read, moved or deleted).

    Gmail, Outlook, Yahoo and iCloud need an app password, not the account password: with 2-Step
    Verification on, create one in the account's security settings.
    """
    host = host or imap_host_for(address)
    with imaplib.IMAP4_SSL(host, timeout=30) as box:
        box.login(address, password)
        box.select("INBOX", readonly=True)
        if "gmail" in host:
            status, data = box.search(None, "X-GM-RAW", f'"{GMAIL_QUERY.format(days=days)}"')
        else:
            since = (datetime.now() - timedelta(days=days)).strftime("%d-%b-%Y")
            status, data = box.search(None, "SINCE", since)
        ids = data[0].split()[-limit * 3:] if status == "OK" and data and data[0] else []
        messages = []
        for num in reversed(ids):  # newest first, so the limit keeps the most recent
            status, parts = box.fetch(num, "(BODY.PEEK[])")
            if status != "OK" or not parts or not isinstance(parts[0], tuple):
                continue
            message = parse_email(parts[0][1])
            if looks_job_related(message):
                messages.append(message)
            if len(messages) >= limit:
                break
    return sorted(messages, key=lambda m: m["received"])


# ---------------------------------------------------------------- one email: raw bytes, .eml file or pasted text

def parse_email(raw: bytes | str) -> dict:
    """An RFC 822 email (an .eml file or IMAP message) as the tracker's dict."""
    message = email.message_from_bytes(raw if isinstance(raw, bytes) else raw.encode("utf-8"), policy=default_policy)
    body = ""
    part = message.get_body(preferencelist=("plain", "html")) if message.is_multipart() or message.get_content_type() \
        in ("text/plain", "text/html") else None
    if part is not None:
        try:
            body = part.get_content()
        except (LookupError, UnicodeDecodeError):
            body = part.get_payload(decode=True).decode("utf-8", "replace")
        if part.get_content_type() == "text/html":
            body = plain_text(body)
    try:
        received = parsedate_to_datetime(message.get("Date")).astimezone(timezone.utc)
    except (TypeError, ValueError):
        received = datetime.now(timezone.utc)
    ident = message.get("Message-ID") or hashlib.sha1(f"{message.get('Subject')}{received}".encode()).hexdigest()
    return {"id": ident.strip(), "received": received.replace(microsecond=0).isoformat(),
            "sender": str(message.get("From", "")), "subject": str(message.get("Subject", "")),
            "body": re.sub(r"\n{3,}", "\n\n", body or "").strip()[:8000]}


def pasted_email(text: str) -> dict:
    """An email copied from a mail app: headers like 'From:' and 'Subject:' are used when present."""
    if re.match(r"^(from|subject|date|to|received|message-id|mime-version|return-path):", text.strip(), re.I):
        parsed = parse_email(text.strip())
        if parsed["body"] or parsed["subject"]:
            return parsed
    subject = next((line.split(":", 1)[1].strip() for line in text.splitlines()
                    if line.lower().startswith("subject:")), text.strip().splitlines()[0][:120] if text.strip() else "")
    sender = next((line.split(":", 1)[1].strip() for line in text.splitlines() if line.lower().startswith("from:")), "")
    return {"id": "pasted-" + hashlib.sha1(text.encode()).hexdigest()[:16],
            "received": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "sender": sender or "(pasted email)", "subject": subject, "body": text.strip()[:8000]}
