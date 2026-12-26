"""Daily run: fetch new posts, videos, lab blog entries and papers, optionally
have Claude flag notable updates, write digests/YYYY-MM-DD.md (and digests/latest.md), update state.

Usage: python -m tracker.main
Env:   ANTHROPIC_API_KEY (optional — enables AI curation; without it the
         tracker writes a raw grouped listing instead)
       X_BEARER_TOKEN  (optional but recommended for reliable X coverage)
"""

from __future__ import annotations

import logging
import os
import sys
from datetime import datetime, timezone

from .config import DIGEST_DIR, load_influencers, load_sources
from .digest import generate_digest, render_raw
from .fetch_arxiv import fetch_arxiv_items
from .fetch_labs import fetch_lab_items
from .fetch_x import fetch_x_items
from .fetch_youtube import fetch_youtube_items
from .state import is_new, load_state, mark_seen, save_state

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)


def main() -> int:
    influencers = load_influencers()
    sources = load_sources()
    state = load_state()

    x_items, x_status = fetch_x_items(influencers, state)
    yt_items = fetch_youtube_items(influencers, state)

    lab_items, lab_failures = fetch_lab_items(sources)
    arxiv_items, arxiv_failures = fetch_arxiv_items(sources)
    failures = lab_failures + arxiv_failures

    fetched = lab_items + arxiv_items + x_items + yt_items
    new_items = [i for i in fetched if is_new(state, i.id)]
    log.info("%d new items (of %d fetched)", len(new_items), len(fetched))

    have_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
    mode = "AI-curated" if have_key else "raw (no API key)"
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    header = (
        f"# LLM Frontier Digest — {today}\n\n"
        f"_Sources: {len(new_items)} new items from "
        f"{sum(1 for i in influencers if i.x)} X accounts ({x_status}), "
        f"{sum(1 for i in influencers if i.youtube)} YouTube channels, "
        f"{len(sources.lab_feeds)} lab blogs and "
        f"{len(sources.arxiv_topics)} arXiv topics. "
        + (f"Could not fetch: {'; '.join(failures)}. " if failures else "") +
        f"Mode: {mode}._\n\n"
    )

    if not new_items:
        body = "_No new posts or videos in the lookback window._\n"
    elif have_key:
        body = generate_digest(new_items)
    else:
        body = render_raw(new_items)

    for item in new_items:
        mark_seen(state, item.id)
    save_state(state)

    DIGEST_DIR.mkdir(parents=True, exist_ok=True)
    content = header + body + "\n"
    today_path = DIGEST_DIR / f"{today}.md"
    if today_path.exists():
        # A delayed cron run can land on the same UTC day as the next one. The
        # earlier items are already marked seen, so overwriting would lose them.
        earlier = today_path.read_text()
        content = f"{content}\n---\n\n{earlier}" if new_items else earlier
    today_path.write_text(content)
    (DIGEST_DIR / "latest.md").write_text(content)
    log.info("Wrote digests/%s.md", today)
    return 0


if __name__ == "__main__":
    sys.exit(main())
