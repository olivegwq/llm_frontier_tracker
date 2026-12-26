"""Fetch official lab blog posts via RSS/Atom (no API key required).

Feeds are listed in config/sources.yaml. A feed that fails is reported and
skipped, so it never stops the others.
"""

from __future__ import annotations

import html
import logging
import re
from datetime import datetime, timedelta, timezone

import requests

from .config import LabFeed, Sources
from .feeds import FeedEntry, parse_feed
from .items import Item

log = logging.getLogger(__name__)

_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; llm-frontier-tracker/1.0)"}
_TAG_RE = re.compile(r"<[^>]+>")


def fetch_lab_items(sources: Sources) -> tuple[list[Item], list[str]]:
    """Return (items, failures). failures are shown in the digest header."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=sources.lab_lookback_hours)
    items: dict[str, Item] = {}
    failures: list[str] = []
    for feed in sources.lab_feeds:
        try:
            resp = requests.get(feed.url, headers=_HEADERS, timeout=30)
            resp.raise_for_status()
            entries = parse_feed(resp.content)
        except Exception as exc:  # one bad feed must not break the run
            log.warning("Failed to fetch lab feed %s: %s", feed.name, exc)
            failures.append(feed.name)
            continue
        if not entries:
            log.warning("Lab feed %s has no readable entries", feed.name)
            failures.append(f"{feed.name} (empty feed)")
        for entry in entries:
            if entry.published >= cutoff and _matches(entry, feed):
                item = _to_item(entry, feed)
                items.setdefault(item.id, item)
    log.info("Lab blogs: %d recent items", len(items))
    return list(items.values()), failures


def _matches(entry: FeedEntry, feed: LabFeed) -> bool:
    if not feed.keywords:
        return True
    text = f"{entry.title} {clean_text(entry.summary)}"
    # Whole words, with an optional plural: "agent" matches "agents" but
    # "RAG" does not match "storage".
    return any(
        re.search(rf"\b{re.escape(word)}s?\b", text, re.IGNORECASE)
        for word in feed.keywords
    )


def _to_item(entry: FeedEntry, feed: LabFeed) -> Item:
    return Item(
        id=f"lab:{entry.id or entry.link}",
        source="lab",
        author=feed.name,
        focus=feed.focus,
        text=f"{clean_text(entry.title)}\n{clean_text(entry.summary)[:500]}".strip(),
        url=entry.link,
        published_at=entry.published,
    )


def clean_text(raw: str) -> str:
    """Drop HTML tags and entities, and collapse whitespace to one line."""
    return " ".join(html.unescape(_TAG_RE.sub(" ", raw)).split())
