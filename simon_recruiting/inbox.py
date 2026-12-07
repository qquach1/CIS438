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
import ssl
from datetime import datetime, timedelta, timezone
from email.policy import default as default_policy
from email.utils import parsedate_to_datetime

from config import DEMO_INBOX_FILE
from jobs import plain_text

# A cheap first pass before any AI: does this email look like it's about a job application, or networking, at all?
JOB_HINTS = re.compile(
    r"appl(y|ied|ying|ication)|candida(te|cy)|interview|assessment|hirevue|codesignal|offer|recruit|talent"
    r"|hiring|position|your (resume|profile)|next steps|greenhouse|lever\.co|workday|icims|ashby|smartrecruiters"
    r"|taleo|successfactors|jobvite|linkedin|indeed"
    r"|coffee chat|informational|referr(al|ed)|introduc(e|tion)|\bintro\b|networking|\balum|\bmba\b", re.I)

IMAP_HOSTS = {"gmail.com": "imap.gmail.com", "googlemail.com": "imap.gmail.com", "outlook.com": "outlook.office365.com",
              "hotmail.com": "outlook.office365.com", "live.com": "outlook.office365.com",
              "yahoo.com": "imap.mail.yahoo.com", "icloud.com": "imap.mail.me.com", "me.com": "imap.mail.me.com"}
# Gmail runs this search itself (X-GM-RAW takes Gmail's search-box syntax), so only matching emails are downloaded.
# LinkedIn and Indeed send far more alerts than application emails, so only their application senders count. The
# second half of the subject words finds networking: recruiters' outreach, replies to coffee-chat requests, referrals.
GMAIL_QUERY = ('newer_than:{days}d -category:promotions (subject:(application OR applying OR applied OR candidacy OR '
               'interview OR assessment OR offer OR "next steps" OR "coffee chat" OR coffee OR "quick chat" OR '
               'informational OR referral OR referred OR intro OR introduction OR opportunity OR MBA) OR '
               'from:(greenhouse OR lever OR myworkday OR workday OR icims OR ashbyhq OR smartrecruiters OR jobvite OR '
               'taleo OR jobs-noreply@linkedin.com OR indeedapply@indeed.com))')


class LoginRefused(imaplib.IMAP4.error):
    """The mail server turned down the address and password."""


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


def imap_quoted(text: str) -> str:
    """Text as one IMAP quoted string (RFC 3501): backslashes and double quotes inside are escaped."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def server_text(err: Exception) -> str:
    """What the mail server said, from an imaplib error (which wraps the server's reply in bytes)."""
    detail = err.args[0] if err.args else err
    return detail.decode(errors="replace") if isinstance(detail, bytes) else str(detail)


def fetch_imap(address: str, password: str, host: str = "", days: int = 60, limit: int = 150,
               skip: set[str] | None = None) -> list[dict]:
    """Recent job-related emails from a mailbox, oldest first. Read-only: the inbox is opened with EXAMINE and
    emails are read with BODY.PEEK, so nothing is marked as read, moved or deleted.

    Gmail, Yahoo and iCloud need an app password, not the account password: with 2-Step Verification on, create
    one in the account's security settings. The server's certificate is checked before the password is sent.

    `skip` holds Message-IDs not to download again (emails the tracker has already read). Emails this call finds
    aren't job-related are added to it, so the next check downloads only mail it hasn't seen.
    """
    skip = set() if skip is None else skip
    host = host or imap_host_for(address)
    with imaplib.IMAP4_SSL(host, ssl_context=ssl.create_default_context(), timeout=30) as box:
        gmail = "X-GM-EXT-1" in box.capabilities or host.endswith("gmail.com")  # Gmail, including Google Workspace
        # Google shows app passwords in groups ("abcd efgh ijkl mnop"), and only app passwords work over IMAP
        try:
            box.login(address, password.replace(" ", "") if gmail else password)
        except (imaplib.IMAP4.error, UnicodeEncodeError) as err:  # imaplib can only send ASCII passwords
            raise LoginRefused(server_text(err)) from err
        box.select("INBOX", readonly=True)
        if gmail:
            status, data = box.search(None, "X-GM-RAW", imap_quoted(GMAIL_QUERY.format(days=days)))
        else:
            since = (datetime.now() - timedelta(days=days)).strftime("%d-%b-%Y")
            status, data = box.search(None, "SINCE", since)
        numbers = data[0].split()[-limit * 3:] if status == "OK" and data and data[0] else []
        known = header_message_ids(box, numbers)
        fresh = [n for n in reversed(numbers) if known.get(n) not in skip]  # newest first: the limit keeps the latest
        messages = []
        for start in range(0, len(fresh), 25):
            for raw in fetch_whole(box, fresh[start:start + 25]):
                try:
                    message = parse_email(raw)
                except Exception:  # noqa: BLE001 (one malformed email shouldn't stop the sync)
                    continue
                if message["id"] in skip:  # an email with no Message-ID is only recognized once it's downloaded
                    continue
                if looks_job_related(message):
                    messages.append(message)
                else:
                    skip.add(message["id"])
            if len(messages) >= limit:
                break
    return sorted(messages[:limit], key=lambda m: m["received"])


def header_message_ids(box: imaplib.IMAP4, numbers: list[bytes]) -> dict[bytes, str]:
    """Message number -> Message-ID, read from the headers alone (a few hundred bytes per email)."""
    found = {}
    for start in range(0, len(numbers), 200):
        status, parts = box.fetch(b",".join(numbers[start:start + 200]), "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
        for part in parts if status == "OK" else []:
            if isinstance(part, tuple) and part[1]:
                ident = message_id(email.message_from_bytes(part[1], policy=default_policy))
                if ident:
                    found[part[0].split()[0]] = ident
    return found


def fetch_whole(box: imaplib.IMAP4, numbers: list[bytes]) -> list[bytes]:
    """The full emails, in the order asked for, with one FETCH command."""
    if not numbers:
        return []
    status, parts = box.fetch(b",".join(numbers), "(BODY.PEEK[])")
    found = {part[0].split()[0]: part[1] for part in parts if isinstance(part, tuple)} if status == "OK" else {}
    return [found[number] for number in numbers if found.get(number)]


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
    ident = message_id(message) or hashlib.sha1(f"{message.get('Subject')}{received}".encode()).hexdigest()
    return {"id": ident, "received": received.replace(microsecond=0).isoformat(),
            "sender": str(message.get("From", "")), "subject": str(message.get("Subject", "")),
            "body": re.sub(r"\n{3,}", "\n\n", body or "").strip()[:8000]}


def message_id(message) -> str:
    """An email's Message-ID, read the same way from a whole email and from its headers alone."""
    try:
        return str(message.get("Message-ID") or "").strip()
    except Exception:  # noqa: BLE001 (a malformed header counts as none)
        return ""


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
