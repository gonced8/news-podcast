import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from news_podcast.feed import append_episode_and_save_feed, save_episodes_json
from news_podcast.news import FEED_LABELS, backfill_feed_urls, is_backfill_date


class BackfillNewsTests(unittest.TestCase):
    def test_recent_dates_use_regular_feeds(self):
        today = date(2026, 12, 7)
        self.assertFalse(is_backfill_date(date(2026, 12, 6), today))
        self.assertFalse(is_backfill_date(date(2026, 12, 5), today))
        self.assertTrue(is_backfill_date(date(2026, 12, 4), today))

    def test_backfill_urls_are_date_bounded_per_topic(self):
        urls = backfill_feed_urls(date(2026, 11, 25))
        self.assertEqual(list(urls), FEED_LABELS)
        query = parse_qs(urlparse(urls["Mundo"][1]).query)
        self.assertEqual(
            query["q"], ["site:publico.pt/2026/11/25/mundo after:2026-11-24 before:2026-11-26"]
        )
        self.assertEqual(query["gl"], ["PT"])


class BackfillFeedTests(unittest.TestCase):
    def test_backfilled_episode_is_inserted_in_date_order_with_original_pub_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp)
            (docs / "_data").mkdir()
            save_episodes_json(
                docs / "_data" / "episodes.json",
                [
                    {"date": "2026-11-30", "title": "b", "url": "https://x/b.m4a",
                     "pub_date": "2026-12-01T01:00:00+00:00"},
                    {"date": "2026-11-24", "title": "a", "url": "https://x/a.m4a",
                     "pub_date": "2026-11-25T01:00:00+00:00"},
                ],
            )
            append_episode_and_save_feed(
                docs,
                episode_date=date(2026, 11, 25),
                title="new",
                description="d",
                url="https://x/new.m4a",
                length=1,
            )
            episodes = json.loads((docs / "_data" / "episodes.json").read_text())
            self.assertEqual([e["date"] for e in episodes], ["2026-11-30", "2026-11-25", "2026-11-24"])
            self.assertEqual(episodes[1]["pub_date"], "2026-11-26T01:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
