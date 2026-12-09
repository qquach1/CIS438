"""News and official updates for international students: OPT, STEM OPT, CPT, H-1B and F-1 visas.

- Google News RSS search: recent coverage from news outlets, universities and immigration law firms
- Federal Register API: the government's official proposed rules, final rules and notices, with
  comment deadlines (https://www.federalregister.gov/developers/documentation/api/v1)
Neither needs an API key. Each runs four searches, at the same time, since each one waits seconds on the network.
"""
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import requests

from config import USER_AGENT

HEADERS = {"User-Agent": USER_AGENT}

TOPICS = {  # topic -> (Google News query, what marks a headline as being about it)
    "OPT & STEM OPT": ('"OPT" OR "Optional Practical Training" OR "STEM OPT" international students',
                       r"\bOPT\b|optional practical training"),
    "CPT": ('"Curricular Practical Training" OR "CPT" international students', r"\bCPT\b|curricular practical"),
    "H-1B": ('"H-1B" visa', r"H-?1B"),
    "F-1 & student visas": ('"F-1" OR "student visa" OR "SEVIS" international students',
                            r"\bF-1\b|student visa|SEVIS|international student"),
}

FEDERAL_REGISTER_TERMS = ('"optional practical training"', '"curricular practical training"', '"H-1B"',
                          '"F-1" nonimmigrant students')


def google_news(query: str, days: int = 30, limit: int = 40, timeout: float = 20) -> list[dict]:
    resp = requests.get("https://news.google.com/rss/search", headers=HEADERS, timeout=timeout, params={
        "q": f"{query} when:{days}d", "hl": "en-US", "gl": "US", "ceid": "US:en"})
    resp.raise_for_status()
    items = []
    for node in ET.fromstring(resp.content).iter("item"):
        source = node.find("source")
        outlet = source.text if source is not None else ""
        title = node.findtext("title", "")
        if outlet and title.endswith(f" - {outlet}"):
            title = title[: -len(outlet) - 3]
        try:
            published = parsedate_to_datetime(node.findtext("pubDate", ""))
        except (TypeError, ValueError):
            published = None
        items.append({"title": title.strip(), "source": outlet, "published": published,
                      "link": node.findtext("link", "")})
    return items[:limit]


def in_parallel(fetch, items: list) -> list:
    """fetch(item) for each item, all at once; results in the items' order."""
    with ThreadPoolExecutor(max_workers=len(items) or 1, thread_name_prefix="news") as pool:
        return list(pool.map(fetch, items))


def visa_news(days: int = 30, per_topic: int = 25) -> list[dict]:
    """Recent headlines on every topic, newest first, each tagged with the topics it's about."""
    def search(query: str) -> list[dict]:
        try:
            return google_news(query, days, per_topic)
        except (requests.RequestException, ET.ParseError):
            return []

    seen, merged = set(), []
    for topic, found in zip(TOPICS, in_parallel(search, [query for query, _ in TOPICS.values()])):
        for item in found:
            key = re.sub(r"\W+", " ", item["title"].lower()).strip()
            if key in seen:
                continue
            seen.add(key)
            item["topics"] = [name for name, (_, marker) in TOPICS.items() if re.search(marker, item["title"], re.I)]
            if not item["topics"]:
                item["topics"] = [topic]
            merged.append(item)
    oldest = datetime(1970, 1, 1, tzinfo=timezone.utc)
    return sorted(merged, key=lambda item: item["published"] or oldest, reverse=True)


def federal_register(limit: int = 12, since_days: int = 365) -> list[dict]:
    """The latest official rules and notices on student work authorization and H-1B, newest first."""
    since = (datetime.now(timezone.utc) - timedelta(days=since_days)).date().isoformat()

    def search(term: str) -> list[dict]:
        try:
            resp = requests.get("https://www.federalregister.gov/api/v1/documents.json", headers=HEADERS,
                                timeout=20, params={
                                    "conditions[term]": term, "conditions[publication_date][gte]": since,
                                    "order": "newest", "per_page": 10,
                                    "fields[]": ["title", "type", "abstract", "publication_date", "html_url",
                                                 "comments_close_on", "agencies", "document_number"]})
            resp.raise_for_status()
            return resp.json().get("results", [])
        except (requests.RequestException, ValueError):  # ValueError: a reply that isn't JSON
            return []

    documents = {}
    for results in in_parallel(search, list(FEDERAL_REGISTER_TERMS)):
        for doc in results:
            agencies = [a.get("name") or a.get("raw_name", "") for a in doc.get("agencies") or []]
            documents[doc["document_number"]] = {
                "title": doc["title"], "type": doc["type"], "date": doc["publication_date"],
                "url": doc["html_url"], "abstract": doc.get("abstract") or "",
                "comments_close": doc.get("comments_close_on"), "agencies": [a for a in agencies if a]}
    relevant = [d for d in documents.values()
                if re.search(r"student|H-1B|practical training|nonimmigrant|F-1|employment authorization|PERM",
                             d["title"] + " " + d["abstract"], re.I)]
    return sorted(relevant, key=lambda d: d["date"], reverse=True)[:limit]
