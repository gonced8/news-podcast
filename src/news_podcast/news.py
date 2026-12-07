"""Fetch news from Google News RSS (Portugal edition) and filter by previous day in Lisbon."""

from __future__ import annotations

import html
import logging
import os
import re
import urllib.parse
from collections import defaultdict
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

# Topic feeds: Portugal (search), World, Business, Technology, Science, Health, Entertainment, Sports (last).
# Portugal = search RSS for "Portugal" in pt-PT; topic IDs from e.g. https://www.fivefilters.org/2021/google-news-rss-feeds/
PORTUGAL_TOPIC_FEEDS = [
    f"https://news.google.com/rss/search?q=Portugal&{_PORTUGAL_PARAMS}",  # Portugal (news about Portugal)
    f"https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRGx1YlY4U0FtVnVHZ0pWVXlnQVAB?{_PORTUGAL_PARAMS}",  # World
    f"https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRGx6TVdZU0FtVnVHZ0pWVXlnQVAB?{_PORTUGAL_PARAMS}",  # Business
    f"https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRGRqTVhZU0FtVnVHZ0pIUWlnQVAB?{_PORTUGAL_PARAMS}",  # Technology
    f"https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRFp0Y1RjU0FtVnVHZ0pWVXlnQVAB?{_PORTUGAL_PARAMS}",  # Science
    f"https://news.google.com/rss/topics/CAAqIQgKIhtDQkFTRGdvSUwyMHZNR3QwTlRFU0FtVnVLQUFQAQ?{_PORTUGAL_PARAMS}",  # Health
    f"https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNREpxYW5RU0FtVnVHZ0pWVXlnQVAB?{_PORTUGAL_PARAMS}",  # Entertainment
    f"https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRFp1ZEdvU0FtVnVHZ0pWVXlnQVAB?{_PORTUGAL_PARAMS}",  # Sports (Portugal edition)
]

# All feeds to fetch (main + topics) for more coverage.
ALL_PORTUGAL_FEEDS = [PORTUGAL_EDITION_RSS] + PORTUGAL_TOPIC_FEEDS
# Labels for logging and doc (same order as ALL_PORTUGAL_FEEDS). Portuguese (pt-PT).
FEED_LABELS = [
    "Principal",  # Main
    "Portugal",
    "Mundo",  # World
    "Negócios",  # Business
    "Tecnologia",  # Technology
    "Ciência",  # Science
    "Saúde",  # Health
    "Entretenimento",  # Entertainment
    "Desporto",  # Sports
]
# Order for the doc: Main first, then topic feeds (by this index).
FEED_ORDER = {label: i for i, label in enumerate(FEED_LABELS)}

# Topic feeds only keep the last few days. For older dates (backfills) we use Google News
# search with after:/before: bounds, restricted to news-site sections (plain keyword search
# returns mostly local press releases). Google ignores the date bounds when site: filters are
# combined with OR, so each topic uses several single-site queries whose results are interleaved.
# "{ymd}" is replaced by the target date as YYYY/MM/DD (Público puts it in article paths).
BACKFILL_MIN_AGE_DAYS = 3
BACKFILL_SEARCH_QUERIES: dict[str, list[str]] = {
    "Principal": ["site:rtp.pt/noticias/politica", "site:rtp.pt/noticias/pais"],
    "Portugal": ["site:sicnoticias.pt/pais", "site:publico.pt/{ymd}/sociedade"],
    "Mundo": ["site:rtp.pt/noticias/mundo", "site:publico.pt/{ymd}/mundo"],
    "Negócios": ["site:rtp.pt/noticias/economia", "site:publico.pt/{ymd}/economia"],
    "Tecnologia": ["site:noticiasaominuto.com/tech", "site:pplware.sapo.pt"],
    "Ciência": ["site:publico.pt/{ymd}/ciencia", "ciência site:sicnoticias.pt"],
    "Saúde": ["site:healthnews.pt/{ymd}", "saúde site:sicnoticias.pt"],
    "Entretenimento": [
        "site:sicnoticias.pt/cultura",
        "site:rtp.pt/noticias/cultura",
        "site:noticiasaominuto.com/fama",
    ],
    "Desporto": ["site:rtp.pt/noticias/desporto", "site:publico.pt/{ymd}/desporto"],
}


def is_backfill_date(target_date: date, today: date | None = None) -> bool:
    """True when target_date is too old for the regular (recent-only) topic feeds."""
    if today is None:
        today = datetime.now(LISBON).date()
    return (today - target_date).days >= BACKFILL_MIN_AGE_DAYS


def backfill_feed_urls(target_date: date) -> dict[str, list[str]]:
    """Date-bounded Google News search feeds (Portugal edition) for target_date, per topic."""
    after = (target_date - timedelta(days=1)).isoformat()
    before = (target_date + timedelta(days=1)).isoformat()
    ymd = target_date.strftime("%Y/%m/%d")
    return {
        label: [
            "https://news.google.com/rss/search?q="
            + urllib.parse.quote_plus(
                f"{query.format(ymd=ymd)} after:{after} before:{before}"
            )
            + f"&{_PORTUGAL_PARAMS}"
            for query in queries
        ]
        for label, queries in BACKFILL_SEARCH_QUERIES.items()
    }


def _interleave(batches: list[list[Article]]) -> list[Article]:
    """Round-robin merge so every source of a topic contributes to its first articles."""
    result: list[Article] = []
    for i in range(max((len(b) for b in batches), default=0)):
        result.extend(b[i] for b in batches if i < len(b))
    return result


def _fetch_backfill_feed(urls: list[str], target_date: date, source_feed: str) -> list[Article]:
    batches = []
    for url in urls:
        try:
            batches.append(_fetch_one_feed(url, target_date, source_feed=source_feed))
        except Exception as e:  # noqa: BLE001
            logger.error("Backfill search for %s failed (skipping): %s", source_feed, e)
    if urls and not batches:
        raise RuntimeError(f"All backfill searches failed for {source_feed}")
    return _interleave(batches)


# Max articles per feed/topic after dedup. Override with NEWS_MAX_ARTICLES_PER_FEED env.
DEFAULT_MAX_ARTICLES_PER_FEED = 5


def get_max_articles_per_feed() -> int:
    """Return max articles per topic from env or default (used after dedup; up to N per feed)."""
    raw = os.environ.get("NEWS_MAX_ARTICLES_PER_FEED", "").strip()
    if not raw:
        return DEFAULT_MAX_ARTICLES_PER_FEED
    try:
        n = int(raw)
        return max(1, n) if n > 0 else DEFAULT_MAX_ARTICLES_PER_FEED
    except ValueError:
        return DEFAULT_MAX_ARTICLES_PER_FEED


@dataclass
class Article:
    """A single news article from the feed."""

    title: str
    url: str
    description: str
    published_at: datetime
    source_feed: str = ""  # Feed label (Main, World, etc.) for ordering and display


def get_previous_day_lisbon(reference: datetime | None = None) -> date:
    """Return the previous calendar day in Lisbon time."""
    if reference is None:
        reference = datetime.now(LISBON)
    else:
        reference = reference.astimezone(LISBON)
    return reference.date() - timedelta(days=1)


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
    source_feed: str = "",
) -> list[Article]:
    """Fetch a single RSS feed and return articles whose pubDate is on target_date in Lisbon."""
    resp = feedparser.parse(
        feed_url,
        request_headers={"User-Agent": "NewsPodcast/1.0 (RSS feed fetcher)"},
    )
    if resp.bozo and getattr(resp, "bozo_exception", None):
        raise RuntimeError(
            f"Failed to parse RSS {feed_url!r}: {resp.bozo_exception}"
        ) from resp.bozo_exception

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
                source_feed=source_feed,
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

    backfill = is_backfill_date(target_date)
    backfill_urls = backfill_feed_urls(target_date) if backfill else {}
    if backfill:
        logger.info("Date %s is older than the topic feeds; using date-bounded search", target_date)

    for i, feed_url in enumerate(ALL_PORTUGAL_FEEDS):
        label = FEED_LABELS[i] if i < len(FEED_LABELS) else f"Feed_{i}"
        logger.info("Fetching RSS feed: %s", label)
        try:
            if backfill:
                batch = _fetch_backfill_feed(backfill_urls.get(label, []), target_date, label)
            else:
                batch = _fetch_one_feed(feed_url, target_date, source_feed=label)
            new_from_feed = sum(1 for a in batch if a.url and a.url not in seen_urls)
            for a in batch:
                if a.url and a.url not in seen_urls:
                    seen_urls.add(a.url)
                    merged.append(a)
            logger.info(
                "RSS feed %s: %d items for date, %d new after dedup",
                label,
                len(batch),
                new_from_feed,
            )
        # Keep collecting when a third-party parser or one feed fails unexpectedly.
        except Exception as e:  # noqa: BLE001
            logger.error(
                "RSS feed %s failed (skipping): %s — URL: %s",
                label,
                e,
                feed_url,
                exc_info=False,
            )
            # Continue with other feeds; do not re-raise

    # Sort by feed only (Main first, then topics). Within each feed we keep RSS order (Google uses relevance, not chronological).
    merged.sort(key=lambda a: FEED_ORDER.get(a.source_feed, 99))
    logger.info(
        "Merged total: %d unique articles from %d feeds (order: feed, then RSS relevance order)",
        len(merged),
        len(ALL_PORTUGAL_FEEDS),
    )

    # Cap to max per topic: take first N per feed (Main, then World, etc.)
    max_per_feed = get_max_articles_per_feed()
    by_feed: dict[str, list[Article]] = defaultdict(list)
    for a in merged:
        by_feed[a.source_feed].append(a)
    result = []
    for label in FEED_LABELS:
        result.extend(by_feed[label][:max_per_feed])
    if len(result) < len(merged):
        logger.info("Capped to max %d per topic: %d articles total", max_per_feed, len(result))
    return result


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
        if a.source_feed:
            lines.append("")
            lines.append(f"**Tópico:** {a.source_feed}")
        summary = _strip_html(a.description) if a.description else ""
        if summary:
            lines.append("")
            lines.append(summary)
        else:
            lines.append("")
            lines.append("(Resumo não disponível no feed.)")
        lines.append("")
        lines.append(f"Fonte: {a.url}")
        lines.append("")
    return "\n".join(lines).strip()


def decode_article_urls(
    articles: list[dict],
    interval: float = 0.5,
) -> list[dict]:
    """Decode Google News redirect URLs to original publisher URLs.

    Each dict should have 'url' (and optionally 'title', 'category').
    Returns a new list with 'url' replaced by the decoded URL when decoding
    succeeds; otherwise keeps the original URL. Uses googlenewsdecoder;
    interval (seconds) between requests to reduce rate limiting.
    """
    from googlenewsdecoder import gnewsdecoder

    result = []
    for i, a in enumerate(articles):
        url = (a.get("url") or "").strip()
        if (
            url
            and "news.google.com" in url
            and ("/rss/articles/" in url or "/articles/" in url or "/read/" in url)
        ):
            try:
                r = gnewsdecoder(url, interval=interval)
                if r.get("status") and r.get("decoded_url"):
                    result.append({**a, "url": r["decoded_url"]})
                    logger.debug("Decoded article URL to %s", r["decoded_url"][:60])
                else:
                    result.append(a)
            # Preserve the original URL if the third-party decoder fails unexpectedly.
            except Exception as e:  # noqa: BLE001
                logger.warning("Failed to decode URL %s: %s", url[:50], e)
                result.append(a)
        else:
            result.append(a)
    return result
