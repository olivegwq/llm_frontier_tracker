"""Offline tests for lab blogs and arXiv, using recorded feeds.

Run: python -m unittest"""

import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import requests

from tracker import fetch_arxiv, fetch_labs
from tracker import main as main_module
from tracker.config import ArxivTopic, LabFeed, Sources, load_sources
from tracker.feeds import parse_feed

FIXTURES = Path(__file__).parent / "fixtures"
MICROSOFT = (FIXTURES / "microsoft_research.rss").read_bytes()  # RSS, 4 posts
NVIDIA = (FIXTURES / "nvidia_developer.atom").read_bytes()  # Atom, 2 posts
ARXIV = (FIXTURES / "arxiv_recsys.atom").read_bytes()  # 3 papers
ARXIV_ERROR = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
<id>http://arxiv.org/api/errors#bad_query</id><title>Error</title>
<summary>bad query</summary><published>2026-12-26T00:00:00Z</published>
</entry></feed>"""
LONG_AGO = 24 * 365 * 100  # hours; keeps the recorded entries in the window


def response(content=b"", status=200):
    resp = requests.Response()
    resp.status_code = status
    resp._content = content
    return resp


def by_url(replies):
    """A requests.get stand-in: reply per URL; an exception is raised."""
    def get(url, **kwargs):
        reply = replies[url]
        if isinstance(reply, Exception):
            raise reply
        return reply
    return get


def sources(feeds=(), topics=(), lookback=LONG_AGO):
    return Sources(list(feeds), list(topics), lookback, lookback)


class ParseFeedTest(unittest.TestCase):
    def test_atom_uses_published_date_and_article_link(self):
        entry = parse_feed(NVIDIA)[0]
        self.assertTrue(entry.title.startswith("Run Any Inference Engine"))
        self.assertEqual(entry.published, datetime(2026, 12, 18, 17, tzinfo=timezone.utc))
        self.assertTrue(entry.link.endswith("-more-modular-dynamo/"))

    def test_rejects_a_web_page(self):
        with self.assertRaises(ValueError):
            parse_feed(b"<html><body>Not a feed</body></html>")


class LabsTest(unittest.TestCase):
    def fetch(self, replies, feeds, **kwargs):
        with mock.patch.object(fetch_labs.requests, "get", side_effect=by_url(replies)):
            return fetch_labs.fetch_lab_items(sources(feeds, **kwargs))

    def test_reads_rss_and_atom(self):
        items, failures = self.fetch(
            {"ms": response(MICROSOFT), "nv": response(NVIDIA)},
            [LabFeed("Microsoft", "ms", "research"), LabFeed("NVIDIA", "nv")],
        )
        self.assertEqual(failures, [])
        self.assertEqual([i.author for i in items], ["Microsoft"] * 4 + ["NVIDIA"] * 2)
        self.assertEqual(len({i.id for i in items}), 6)
        self.assertTrue(all(i.source == "lab" and i.url.startswith("https://") for i in items))
        self.assertNotIn("<p>", items[0].text)

    def test_failing_feeds_do_not_stop_the_others(self):
        items, failures = self.fetch(
            {
                "down": requests.ConnectionError("no route"),
                "gone": response(status=404),
                "html": response(b"<!DOCTYPE html><html><br></html>"),
                "empty": response(b"<rss><channel/></rss>"),
                "nv": response(NVIDIA),
            },
            [LabFeed(n, n) for n in ("down", "gone", "html", "empty", "nv")],
        )
        self.assertEqual(len(items), 2)
        self.assertEqual(failures, ["down", "gone", "html", "empty (empty feed)"])

    def test_keywords_match_whole_words(self):
        def titles(*keywords):
            items, _ = self.fetch({"ms": response(MICROSOFT)},
                                  [LabFeed("Microsoft", "ms", keywords=list(keywords))])
            return [i.text.splitlines()[0] for i in items]

        self.assertEqual(len(titles("NeurIPS")), 1)
        self.assertEqual(len(titles("refusal")), 1)
        self.assertEqual(titles("refus"), [])

    def test_skips_old_posts(self):
        self.assertEqual(self.fetch({"ms": response(MICROSOFT)},
                                    [LabFeed("Microsoft", "ms")], lookback=0), ([], []))


class ArxivTest(unittest.TestCase):
    def fetch(self, replies, topics, **kwargs):
        with (
            mock.patch.object(fetch_arxiv.requests, "get", side_effect=replies) as get,
            mock.patch.object(fetch_arxiv.time, "sleep"),
        ):
            result = fetch_arxiv.fetch_arxiv_items(sources(topics=topics, **kwargs))
        self.assertEqual(get.call_count, len(replies))
        return result

    def test_reads_papers(self):
        items, failures = self.fetch([response(ARXIV)], [ArxivTopic("RecSys", "cat:cs.IR")])
        self.assertEqual(failures, [])
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0].id, "arxiv:2612.41137")  # no version suffix
        self.assertEqual(items[0].url, "https://arxiv.org/abs/2612.41137")
        self.assertEqual(items[0].author, "RecSys")
        self.assertEqual(items[0].metrics, "Fengshi Zhang, Cong Xu, Xiyan Ding et al.")

    def test_paper_in_two_topics_is_listed_under_the_first(self):
        items, _ = self.fetch([response(ARXIV)] * 2, [ArxivTopic("A", "a"), ArxivTopic("B", "b")])
        self.assertEqual([i.author for i in items], ["A"] * 3)

    def test_failing_topics_do_not_stop_the_others(self):
        items, failures = self.fetch(
            [requests.Timeout("slow"), response(ARXIV_ERROR), response(ARXIV)],
            [ArxivTopic("A", "a"), ArxivTopic("B", "b"), ArxivTopic("C", "c")],
        )
        self.assertEqual(len(items), 3)
        self.assertEqual(failures, ["arXiv A", "arXiv B"])

    def test_retries_when_rate_limited(self):
        items, failures = self.fetch([response(status=429), response(ARXIV)],
                                     [ArxivTopic("A", "a")])
        self.assertEqual((len(items), failures), (3, []))

    def test_skips_old_papers(self):
        self.assertEqual(self.fetch([response(ARXIV)], [ArxivTopic("A", "a")], lookback=0),
                         ([], []))


class DigestTest(unittest.TestCase):
    def test_config_loads(self):
        config = load_sources()
        self.assertTrue(config.lab_feeds and config.arxiv_topics)
        self.assertEqual(len({f.url for f in config.lab_feeds}), len(config.lab_feeds))

    def test_run_lists_new_sources_and_names_failures(self):
        config = sources(
            [LabFeed("NVIDIA", "nv", "inference"), LabFeed("Broken Lab", "down")],
            [ArxivTopic("RecSys", "q")],
        )
        replies = by_url({
            "nv": response(NVIDIA),
            "down": requests.ConnectionError("no route"),
            fetch_arxiv._API_URL: response(ARXIV),
        })
        state = {"seen_ids": ["arxiv:2612.41137"]}
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}),
            mock.patch.object(main_module, "DIGEST_DIR", Path(tmp)),
            mock.patch.object(main_module, "load_influencers", return_value=[]),
            mock.patch.object(main_module, "load_sources", return_value=config),
            mock.patch.object(main_module, "load_state", return_value=state),
            mock.patch.object(main_module, "save_state"),
            mock.patch.object(main_module, "fetch_x_items", return_value=([], "test")),
            mock.patch.object(main_module, "fetch_youtube_items", return_value=[]),
            # fetch_labs and fetch_arxiv share this one requests module
            mock.patch.object(requests, "get", side_effect=replies),
        ):
            self.assertEqual(main_module.main(), 0)
            digest = (Path(tmp) / "latest.md").read_text()
        self.assertIn("4 new items", digest)  # one of the three papers was seen
        self.assertIn("Could not fetch: Broken Lab.", digest)
        self.assertLess(digest.index("## Lab blogs"), digest.index("## arXiv papers"))
        self.assertIn("### NVIDIA — inference\n", digest)
        self.assertIn("### RecSys\n", digest)
        self.assertEqual(len(state["seen_ids"]), 5)


if __name__ == "__main__":
    unittest.main()
