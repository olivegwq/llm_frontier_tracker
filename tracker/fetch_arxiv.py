"""Fetch new papers from the public arXiv API (no key required).

Topics and their queries live in config/sources.yaml. Papers appear in the
API days after their submission date (longer over weekends), so arXiv has its
own, longer lookback window; state.json still keeps repeats out.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from .config import ArxivTopic, Sources
from .feeds import FeedEntry, parse_atom
from .items import Item

log = logging.getLogger(__name__)

_API_URL = "https://export.arxiv.org/api/query"
_HEADERS = {"User-Agent": "llm-frontier-tracker/1.0"}
_DELAY_SECONDS = 3  # arXiv asks clients to wait 3 seconds between requests
_ATTEMPTS = 3
_ID_RE = re.compile(r"/abs/(.+?)(?:v\d+)?$")


def fetch_arxiv_items(sources: Sources) -> tuple[list[Item], list[str]]:
    """Return (items, failures). A paper matching two topics is listed once."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=sources.arxiv_lookback_hours)
    items: dict[str, Item] = {}
    failures: list[str] = []
    for i, topic in enumerate(sources.arxiv_topics):
        if i:
            time.sleep(_DELAY_SECONDS)
        try:
            entries = _query(topic)
        except Exception as exc:  # one bad topic must not break the run
            log.warning("Failed to fetch arXiv topic %s: %s", topic.name, exc)
            failures.append(f"arXiv {topic.name}")
            continue
        for entry in entries:
            match = _ID_RE.search(entry.id)
            if not match or entry.published < cutoff:
                continue
            item = _to_item(entry, match.group(1), topic)
            items.setdefault(item.id, item)
    log.info("arXiv: %d recent items", len(items))
    return list(items.values()), failures


def _query(topic: ArxivTopic) -> list[FeedEntry]:
    params = {
        "search_query": topic.query,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
        "max_results": topic.max_items,
    }
    for attempt in range(1, _ATTEMPTS + 1):
        resp = requests.get(_API_URL, params=params, headers=_HEADERS, timeout=60)
        if resp.status_code not in (429, 503) or attempt == _ATTEMPTS:
            break
        log.warning("arXiv returned %s, retrying", resp.status_code)
        time.sleep(_DELAY_SECONDS * 2 ** attempt)
    resp.raise_for_status()
    entries = parse_atom(resp.content)
    # Bad queries come back as HTTP 200 with one entry describing the error.
    if entries and "/api/errors" in entries[0].id:
        raise ValueError(entries[0].summary)
    return entries


def _to_item(entry: FeedEntry, paper_id: str, topic: ArxivTopic) -> Item:
    title = " ".join(entry.title.split())
    abstract = " ".join(entry.summary.split())
    authors = ", ".join(entry.authors[:3]) + (" et al." if len(entry.authors) > 3 else "")
    return Item(
        id=f"arxiv:{paper_id}",
        source="arxiv",
        author=topic.name,
        focus="",
        text=f"{title}\n{abstract[:800]}".strip(),
        url=f"https://arxiv.org/abs/{paper_id}",
        published_at=entry.published,
        metrics=authors,
    )
