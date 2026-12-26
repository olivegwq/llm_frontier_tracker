"""Offline tests for the no-key path. Run: python -m unittest"""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from tracker import main as main_module
from tracker import state as state_module
from tracker.config import Influencer, Sources
from tracker.digest import render_raw
from tracker.items import Item

ROSTER = [Influencer(name="Ada", focus="LLM", x="ada", youtube="AdaTube")]


def make_item(id="x:1", source="x", author="Ada", text="Hello", hour=12, **kwargs):
    return Item(
        id=id, source=source, author=author, focus="LLM", text=text,
        url=f"https://example.com/{id}",
        published_at=datetime(2026, 1, 2, hour, tzinfo=timezone.utc), **kwargs,
    )


class RenderRawTest(unittest.TestCase):
    def test_groups_by_source_then_author(self):
        out = render_raw([
            make_item("yt:1", "youtube", "Zed"),
            make_item("x:1", "x", "Zed"),
            make_item("x:2", "x", "Ada"),
        ])
        order = [line for line in out.splitlines() if line.startswith("#")]
        self.assertEqual(order, [
            "## X / Twitter", "### Ada — LLM", "### Zed — LLM",
            "## YouTube", "### Zed — LLM",
        ])

    def test_lists_newest_first(self):
        out = render_raw([make_item("x:1", text="Older", hour=8),
                          make_item("x:2", text="Newer", hour=9)])
        self.assertLess(out.index("Newer"), out.index("Older"))

    def test_line_has_first_text_line_link_time_and_metrics(self):
        out = render_raw([make_item(text="Title\ndescription", metrics="3 likes")])
        self.assertIn(
            "- [Title](https://example.com/x:1) — 2026-01-02 12:00 UTC · 3 likes", out)
        self.assertNotIn("description", out)

    def test_blank_text_and_unused_source(self):
        out = render_raw([make_item(text="  ")])
        self.assertIn("[(no text)]", out)
        self.assertNotIn("## YouTube", out)


class NoKeyRunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.digests = Path(tmp.name) / "digests"
        self.state_path = Path(tmp.name) / "state.json"

    def run_main(self, x_items=(), yt_items=(), key=""):
        # The workflow passes an unset secret as an empty string, not as unset.
        env = {"ANTHROPIC_API_KEY": key}
        path = self.state_path
        with (
            mock.patch.dict(os.environ, env),
            mock.patch.dict(sys.modules, {"anthropic": None}),  # import would fail
            mock.patch.object(main_module, "DIGEST_DIR", self.digests),
            mock.patch.object(main_module, "load_influencers", return_value=ROSTER),
            mock.patch.object(main_module, "load_sources", return_value=Sources([], [])),
            mock.patch.object(main_module, "load_state",
                              side_effect=lambda: state_module.load_state(path)),
            mock.patch.object(main_module, "save_state",
                              side_effect=lambda s: state_module.save_state(s, path)),
            mock.patch.object(main_module, "fetch_x_items",
                              return_value=(list(x_items), "test")),
            mock.patch.object(main_module, "fetch_youtube_items",
                              return_value=list(yt_items)),
        ):
            self.assertEqual(main_module.main(), 0)
        return (self.digests / "latest.md").read_text()

    def dated_digest(self):
        (path,) = self.digests.glob("2*.md")
        return path.read_text()

    def test_writes_raw_digest_and_marks_items_seen(self):
        out = self.run_main([make_item("x:1")], [make_item("yt:1", "youtube")])
        self.assertIn("2 new items", out)
        self.assertIn("Mode: raw (no API key)", out)
        self.assertIn("## X / Twitter", out)
        self.assertIn("## YouTube", out)
        self.assertEqual(self.dated_digest(), out)
        seen = json.loads(self.state_path.read_text())["seen_ids"]
        self.assertEqual(seen, ["x:1", "yt:1"])

    def test_nothing_fetched(self):
        out = self.run_main()
        self.assertIn("0 new items", out)
        self.assertIn("_No new posts or videos in the lookback window._", out)
        self.assertNotIn("##", out)

    def test_nothing_new_does_not_call_claude(self):
        self.state_path.write_text(json.dumps({"seen_ids": ["x:1"]}))
        with mock.patch.object(main_module, "generate_digest") as generate:
            out = self.run_main([make_item("x:1")], key="test-key")
        generate.assert_not_called()
        self.assertIn("_No new posts or videos in the lookback window._", out)

    def test_second_run_same_day_keeps_first_digest(self):
        self.run_main([make_item("x:1", text="First")])
        out = self.run_main([make_item("x:2", text="Second")])
        self.assertLess(out.index("[Second]"), out.index("[First]"))
        self.assertEqual(self.dated_digest(), out)

    def test_empty_second_run_leaves_digest_unchanged(self):
        first = self.run_main([make_item("x:1")])
        self.assertEqual(self.run_main([make_item("x:1")]), first)
        self.assertEqual(self.dated_digest(), first)


if __name__ == "__main__":
    unittest.main()
