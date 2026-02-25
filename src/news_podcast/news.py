"""Fetch news from Google News RSS (Portugal edition) and filter by previous day in Lisbon."""

from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import feedparser

logger = logging.getLogger(__name__)

LISBON = ZoneInfo("Europe/Lisbon")

# Portugal edition: main feed + topic feeds (same locale = more articles for the day).
# Topic IDs are shared across locales; we append hl/gl/ceid for pt-PT / PT.
_PORTUGAL_PARAMS = "hl=pt-PT&gl=PT&ceid=PT:pt"
PORTUGAL_EDITION_RSS = f"https://news.google.com/rss?{_PORTUGAL_PARAMS}"

# Topic feeds (World, Business, Technology, Science, Health, Entertainment) in Portugal edition.
# See e.g. https://www.fivefilters.org/2021/google-news-rss-feeds/
PORTUGAL_TOPIC_FEEDS = [
    f"https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRGx1YlY4U0FtVnVHZ0pWVXlnQVAB?{_PORTUGAL_PARAMS}",  # World
    f"https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRGx6TVdZU0FtVnVHZ0pWVXlnQVAB?{_PORTUGAL_PARAMS}",  # Business
    f"https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRGRqTVhZU0FtVnVHZ0pIUWlnQVAB?{_PORTUGAL_PARAMS}",  # Technology
    f"https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRFp0Y1RjU0FtVnVHZ0pWVXlnQVAB?{_PORTUGAL_PARAMS}",  # Science
    f"https://news.google.com/rss/topics/CAAqIQgKIhtDQkFTRGdvSUwyMHZNR3QwTlRFU0FtVnVLQUFQAQ?{_PORTUGAL_PARAMS}",   # Health
    f"https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNREpxYW5RU0FtVnVHZ0pWVXlnQVAB?{_PORTUGAL_PARAMS}",  # Entertainment
]

# All feeds to fetch (main + topics) for more coverage.
ALL_PORTUGAL_FEEDS = [PORTUGAL_EDITION_RSS] + PORTUGAL_TOPIC_FEEDS
# Labels for logging (same order as ALL_PORTUGAL_FEEDS).
FEED_LABELS = ["Main", "World", "Business", "Technology", "Science", "Health", "Entertainment"]


@dataclass
class Article:
    """A single news article from the feed."""

    title: str
    url: str
    description: str
    published_at: datetime


def get_previous_day_lisbon(reference: datetime | None = None) -> date:
    """Return the previous calendar day in Lisbon time."""
    if reference is None:
        reference = datetime.now(LISBON)
    else:
        reference = reference.astimezone(LISBON)
    return (reference.date() - timedelta(days=1))


def _strip_html(text: str) -> str:
    """Remove HTML tags and decode entities so NotebookLM gets plain text (works better for audio)."""
    if not text:
        return ""
    # Remove tags
    plain = re.sub(r"<[^>]+>", " ", text)
    # Decode &nbsp; &amp; etc.
    plain = html.unescape(plain)
    # Normalize whitespace
    plain = re.sub(r"\s+", " ", plain).strip()
    return plain


def _parse_pubdate(entry: feedparser.FeedParserDict) -> datetime | None:
    """Parse pubDate from feed entry to timezone-aware datetime (UTC then convert to Lisbon for date check)."""
    raw = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
    if raw is None:
        return None
    try:
        # feedparser gives time.struct_time in UTC
        dt = datetime(*raw[:6], tzinfo=ZoneInfo("UTC"))
        return dt
    except (TypeError, ValueError):
        return None


def _fetch_one_feed(
    feed_url: str,
    target_date: date,
) -> list[Article]:
    """Fetch a single RSS feed and return articles whose pubDate is on target_date in Lisbon."""
    resp = feedparser.parse(
        feed_url,
        request_headers={"User-Agent": "NewsPodcast/1.0 (RSS feed fetcher)"},
    )
    if resp.bozo and getattr(resp, "bozo_exception", None):
        raise RuntimeError(f"Failed to parse RSS {feed_url!r}: {resp.bozo_exception}") from resp.bozo_exception

    start = datetime(target_date.year, target_date.month, target_date.day, 0, 0, 0, tzinfo=LISBON)
    end = start.replace(hour=23, minute=59, second=59, microsecond=999999)

    articles: list[Article] = []
    for entry in resp.get("entries", []):
        dt = _parse_pubdate(entry)
        if dt is None:
            continue
        dt_lisbon = dt.astimezone(LISBON)
        if not (start <= dt_lisbon <= end):
            continue

        title = getattr(entry, "title", "") or ""
        link = getattr(entry, "link", "") or ""
        description = getattr(entry, "description", "") or getattr(entry, "summary", "") or ""

        articles.append(
            Article(
                title=title,
                url=link,
                description=description,
                published_at=dt,
            )
        )
    return articles


def fetch_articles_for_date(target_date: date) -> list[Article]:
    """
    Fetch all Portugal-edition feeds (main + topics), filter by target_date in Lisbon, merge and deduplicate by URL.
    Failed feeds are logged and skipped so the rest can still contribute.
    """
    seen_urls: set[str] = set()
    merged: list[Article] = []

    for i, feed_url in enumerate(ALL_PORTUGAL_FEEDS):
        label = FEED_LABELS[i] if i < len(FEED_LABELS) else f"Feed_{i}"
        logger.info("Fetching RSS feed: %s", label)
        try:
            batch = _fetch_one_feed(feed_url, target_date)
            new_from_feed = sum(1 for a in batch if a.url and a.url not in seen_urls)
            for a in batch:
                if a.url and a.url not in seen_urls:
                    seen_urls.add(a.url)
                    merged.append(a)
            logger.info("RSS feed %s: %d items for date, %d new after dedup", label, len(batch), new_from_feed)
        except Exception as e:
            logger.error(
                "RSS feed %s failed (skipping): %s — URL: %s",
                label,
                e,
                feed_url,
                exc_info=False,
            )
            # Continue with other feeds; do not re-raise

    # Sort by published_at so the document order is chronological
    merged.sort(key=lambda a: a.published_at)
    logger.info("Merged total: %d unique articles from %d feeds", len(merged), len(ALL_PORTUGAL_FEEDS))
    return merged


def build_news_document(articles: list[Article], target_date: date) -> str:
    """Build a single Markdown document for NotebookLM from the day's articles.

    Format is tuned for NotebookLM: plain text (no HTML), clear headings per story,
    and short source lines so the model can generate a coherent audio overview.
    """
    lines = [
        f"# Notícias de {target_date.isoformat()}",
        "",
        "Resumo das principais notícias do dia (edição Portugal do Google News).",
        "",
    ]
    for i, a in enumerate(articles, 1):
        lines.append(f"## {i}. {a.title}")
        summary = _strip_html(a.description) if a.description else ""
        if summary:
            lines.append("")
            lines.append(summary)
        lines.append("")
        lines.append(f"Fonte: {a.url}")
        lines.append("")
    return "\n".join(lines).strip()
