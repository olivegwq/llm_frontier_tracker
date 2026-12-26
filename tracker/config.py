"""Load the influencer roster and shared paths."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "config" / "influencers.yaml"
SOURCES_PATH = REPO_ROOT / "config" / "sources.yaml"
STATE_PATH = REPO_ROOT / "data" / "state.json"
DIGEST_DIR = REPO_ROOT / "digests"

# Items older than this are ignored even if never seen before, so a stalled
# job doesn't dump weeks of backlog into one digest.
LOOKBACK_HOURS = 36


@dataclasses.dataclass
class Influencer:
    name: str
    focus: str = ""
    x: str | None = None
    youtube: str | None = None


@dataclasses.dataclass
class LabFeed:
    name: str
    url: str
    focus: str = ""
    # Keep only entries mentioning one of these; empty keeps everything.
    keywords: list[str] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class ArxivTopic:
    name: str
    query: str  # arXiv API search_query syntax
    max_items: int = 8


@dataclasses.dataclass
class Sources:
    lab_feeds: list[LabFeed]
    arxiv_topics: list[ArxivTopic]
    lab_lookback_hours: int = 72
    arxiv_lookback_hours: int = 120


def load_sources(path: Path = SOURCES_PATH) -> Sources:
    raw = yaml.safe_load(path.read_text()) or {}
    labs = raw.get("lab_feeds") or {}
    arxiv = raw.get("arxiv") or {}
    return Sources(
        lab_feeds=[LabFeed(**entry) for entry in labs.get("feeds") or []],
        arxiv_topics=[ArxivTopic(**entry) for entry in arxiv.get("topics") or []],
        lab_lookback_hours=labs.get("lookback_hours", Sources.lab_lookback_hours),
        arxiv_lookback_hours=arxiv.get("lookback_hours", Sources.arxiv_lookback_hours),
    )


def load_influencers(path: Path = CONFIG_PATH) -> list[Influencer]:
    raw = yaml.safe_load(path.read_text())
    return [Influencer(**entry) for entry in raw["influencers"]]
