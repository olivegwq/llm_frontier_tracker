import unittest
from unittest import mock

from tracker.fetch_youtube import resolve_channel_id

OWN = "UC" + "a" * 22
FEATURED = "UC" + "b" * 22
CANONICAL = f'<link rel="canonical" href="https://www.youtube.com/channel/{OWN}">'


class ResolveChannelIdTest(unittest.TestCase):
    def resolve(self, page, cache):
        with mock.patch("tracker.fetch_youtube.requests.get") as get:
            get.return_value.text = page
            return resolve_channel_id("ada", cache)

    def test_uses_own_channel_not_featured_one(self):
        cache = {}
        page = f'{{"channelId":"{FEATURED}"}}{CANONICAL}'
        self.assertEqual(self.resolve(page, cache), OWN)
        self.assertEqual(cache, {"ada": OWN})

    def test_does_not_cache_a_page_without_canonical_link(self):
        cache = {}
        self.assertIsNone(self.resolve(f'{{"channelId":"{FEATURED}"}}', cache))
        self.assertEqual(cache, {})
