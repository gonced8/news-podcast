"""Podcast RSS feed generation and episode list management."""

from __future__ import annotations

import html
import json
import logging
import os
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

from news_podcast.news import FEED_LABELS

logger = logging.getLogger(__name__)

FEED_TITLE = "Notícias do Dia"
FEED_DESCRIPTION = "Resumo diário das principais notícias (edição Portugal), em formato podcast com dois apresentadores. Gerado por IA."
_DEFAULT_FEED_LINK = "https://news-podcast.goncaloraposo.com"
FEED_LANGUAGE = "pt-pt"


def get_feed_link() -> str:
    """Site / channel link (env FEED_LINK overrides default)."""
    return os.environ.get("FEED_LINK", "").strip() or _DEFAULT_FEED_LINK


def get_feed_image() -> str:
    """itunes:image href (env FEED_IMAGE, else FEED_LINK/artwork.png)."""
    env = os.environ.get("FEED_IMAGE", "").strip()
    if env:
        return env
    link = get_feed_link().rstrip("/")
    return f"{link}/artwork.png"


def get_feed_self_url() -> str:
    """atom:link rel=self href (env FEED_URL, else FEED_LINK/feed.xml)."""
    env = os.environ.get("FEED_URL", "").strip()
    if env:
        return env
    return f"{get_feed_link().rstrip('/')}/feed.xml"


def build_episode_description_html(
    intro: str,
    articles: list[dict],
) -> str:
    """Build HTML description with intro and articles grouped by category (with links)."""
    parts = [f"<p>{html.escape(intro)}</p>"]
    by_category: dict[str, list[dict]] = defaultdict(list)
    for a in articles:
        cat = a.get("category") or "Notícias"
        by_category[cat].append(a)
    for label in FEED_LABELS:
        items = by_category.get(label)
        if not items:
            continue
        parts.append(f"<h3>{html.escape(label)}</h3>")
        parts.append("<ul>")
        for a in items:
            title = html.escape((a.get("title") or "").strip())
            url = (a.get("url") or "").strip()
            url_escaped = html.escape(url)
            if url:
                parts.append(f'<li><a href="{url_escaped}">{title}</a></li>')
            else:
                parts.append(f"<li>{title}</li>")
        parts.append("</ul>")
    # Any category not in FEED_LABELS (e.g. legacy data)
    for cat, items in sorted(by_category.items()):
        if cat in FEED_LABELS:
            continue
        parts.append(f"<h3>{html.escape(cat)}</h3>")
        parts.append("<ul>")
        for a in items:
            title = html.escape((a.get("title") or "").strip())
            url = (a.get("url") or "").strip()
            url_escaped = html.escape(url)
            if url:
                parts.append(f'<li><a href="{url_escaped}">{title}</a></li>')
            else:
                parts.append(f"<li>{title}</li>")
        parts.append("</ul>")
    return "\n".join(parts)


def _enclosure_type_from_url(url: str) -> str:
    """Return MIME type for enclosure from URL path (e.g. .m4a -> audio/mp4)."""
    path = url.split("?")[0].lower()
    if path.endswith(".m4a"):
        return "audio/mp4"
    if path.endswith(".mp3"):
        return "audio/mpeg"
    return "audio/mpeg"


def _format_rfc822_datetime(dt: datetime) -> str:
    """Format datetime for RSS pubDate (RFC 822): e.g. 'Thu, 20 Dec 2018 15:00:40 GMT' or '... +0200'."""
    time_part = dt.strftime("%a, %d %b %Y %H:%M:%S")
    if dt.tzinfo is not None:
        offset = dt.strftime("%z")  # e.g. +0000, +0200
        tz_str = "GMT" if offset == "+0000" else offset
    else:
        tz_str = "GMT"  # treat naive as UTC
    return f"{time_part} {tz_str}"


def _seconds_to_hhmmss(seconds: int) -> str:
    """Convert duration in seconds to HH:MM:SS for itunes:duration (H optional if < 1 hour)."""
    h, remainder = divmod(seconds, 3600)
    m, s = divmod(remainder, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def build_rss_item(
    title: str,
    description: str,
    pub_date: datetime,
    enclosure_url: str,
    enclosure_length: int | None = None,
    guid: str | None = None,
    duration_seconds: int | None = None,
    explicit: bool = False,
    episode_type: str = "full",
) -> ET.Element:
    """Build a single <item> for the RSS channel."""
    item = ET.Element("item")
    ET.SubElement(item, "title").text = title
    ET.SubElement(item, "description").text = description
    ET.SubElement(item, "pubDate").text = _format_rfc822_datetime(pub_date)
    enc_type = _enclosure_type_from_url(enclosure_url)
    enc = ET.SubElement(item, "enclosure", attrib={"url": enclosure_url, "type": enc_type})
    if enclosure_length is not None:
        enc.set("length", str(enclosure_length))
    # guid: unique id for the episode (RSS 2.0); we use enclosure URL so clients can deduplicate
    ET.SubElement(item, "guid", attrib={"isPermaLink": "true"}).text = (
        guid if guid is not None else enclosure_url
    )
    if duration_seconds is not None:
        ET.SubElement(item, "itunes:duration").text = _seconds_to_hhmmss(duration_seconds)
    ET.SubElement(item, "itunes:explicit").text = "true" if explicit else "false"
    ET.SubElement(item, "itunes:episodeType").text = episode_type
    return item


def build_feed_xml(episodes: list[dict]) -> str:
    """
    Build RSS 2.0 / iTunes-compatible feed XML (Spotify Podcast Delivery Specification).

    Each episode dict may have: title, description, pub_date, url, length, duration_seconds,
    explicit (optional), episode_type (optional). guid is derived from url when not present.
    """
    # Attribute order for consistent feed formatting (atom, itunes, version)
    root = ET.Element(
        "rss",
        attrib={
            "xmlns:atom": "http://www.w3.org/2005/Atom",
            "xmlns:itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd",
            "version": "2.0",
        },
    )
    channel = ET.SubElement(root, "channel")
    feed_link = get_feed_link()
    feed_image = get_feed_image()
    ET.SubElement(channel, "title").text = FEED_TITLE
    ET.SubElement(channel, "description").text = FEED_DESCRIPTION
    ET.SubElement(channel, "link").text = feed_link
    ET.SubElement(channel, "language").text = FEED_LANGUAGE
    ET.SubElement(channel, "itunes:image", attrib={"href": feed_image})
    # itunes:author required by spec 5.8; email required by podcast validators (managingEditor + itunes:owner)
    feed_author = os.environ.get("FEED_AUTHOR", "").strip() or FEED_TITLE
    feed_email = os.environ.get("FEED_EMAIL", "").strip()
    ET.SubElement(channel, "itunes:author").text = feed_author
    if feed_email:
        ET.SubElement(channel, "managingEditor").text = feed_email
        owner = ET.SubElement(channel, "itunes:owner")
        ET.SubElement(owner, "itunes:name").text = feed_author
        ET.SubElement(owner, "itunes:email").text = feed_email
    # Channel-level itunes:category (required by Spotify/Apple)
    feed_category = os.environ.get("FEED_CATEGORY", "News").strip() or "News"
    cat_elem = ET.SubElement(channel, "itunes:category", attrib={"text": feed_category})
    feed_category_sub = os.environ.get("FEED_CATEGORY_SUB", "").strip()
    if feed_category_sub:
        ET.SubElement(cat_elem, "itunes:category", attrib={"text": feed_category_sub})
    # Channel-level itunes:explicit
    feed_explicit = os.environ.get("FEED_EXPLICIT", "false").strip().lower() == "true"
    ET.SubElement(channel, "itunes:explicit").text = "true" if feed_explicit else "false"
    # atom:link self for discovery (branded URL even when enclosure URLs are on archive.org)
    feed_url = get_feed_self_url()
    ET.SubElement(
        channel,
        "atom:link",
        attrib={
            "href": feed_url,
            "rel": "self",
            "type": "application/rss+xml",
        },
    )
    ET.SubElement(channel, "lastBuildDate").text = _format_rfc822_datetime(
        datetime.now(timezone.utc)
    )
    for ep in episodes:
        enclosure_url = (ep.get("url") or "").strip()
        if not enclosure_url:
            continue  # skip placeholders (no URL yet); they stay in episodes.json until upload
        pub = ep.get("pub_date")
        if isinstance(pub, str):
            pub = datetime.fromisoformat(pub.replace("Z", "+00:00"))
        description = ep.get("description", "")
        if ep.get("articles"):
            description = build_episode_description_html(description, ep["articles"])
        ep_explicit = ep.get("explicit")
        if ep_explicit is None:
            ep_explicit = feed_explicit
        else:
            ep_explicit = bool(ep_explicit)
        episode_type = ep.get("episode_type") or "full"
        item = build_rss_item(
            title=ep["title"],
            description=description,
            pub_date=pub,
            enclosure_url=enclosure_url,
            enclosure_length=ep.get("length"),
            guid=ep.get("guid"),
            duration_seconds=ep.get("duration_seconds"),
            explicit=ep_explicit,
            episode_type=episode_type,
        )
        channel.append(item)
    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    xml_str = ET.tostring(
        root,
        encoding="unicode",
        default_namespace="",
        method="xml",
    )
    # Match previous feed style: single quotes, lowercase utf-8 (ElementTree outputs "UTF-8" and double quotes)
    return "<?xml version='1.0' encoding='utf-8'?>\n" + xml_str


def load_episodes_json(path: Path) -> list[dict]:
    """Load episodes list from JSON file; return [] if missing or invalid."""
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def save_episodes_json(path: Path, episodes: list[dict]) -> None:
    """Save episodes list to JSON file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(episodes, indent=2, ensure_ascii=False), encoding="utf-8")


def _should_backfill_title(existing_title: object, episode_date: date) -> bool:
    """Return True when the existing title is blank or still just a date/placeholder."""
    if not isinstance(existing_title, str):
        return True
    normalized = existing_title.strip()
    if not normalized:
        return True
    date_str = episode_date.isoformat()
    if normalized == date_str:
        return True
    return normalized == f"Notícias de {date_str}"


def update_episode_url(
    docs_dir: Path,
    episode_date: date,
    url: str,
    length: int | None = None,
    duration_seconds: int | None = None,
    title: str | None = None,
    description: str | None = None,
    articles: list[dict] | None = None,
) -> bool:
    """
    Find an episode with the given date; set its URL metadata and rebuild the feed.

    Besides URL/length/duration, this can also backfill title/description/articles when
    placeholders were created without complete metadata.

    Returns True if an episode was updated, False otherwise.
    """
    episodes_path = docs_dir / "_data" / "episodes.json"
    episodes = load_episodes_json(episodes_path)
    date_str = episode_date.isoformat()
    for ep in episodes:
        if ep.get("date") == date_str:
            ep["url"] = url
            if length is not None:
                ep["length"] = length
            if duration_seconds is not None:
                ep["duration_seconds"] = duration_seconds
            if title and _should_backfill_title(ep.get("title"), episode_date):
                ep["title"] = title
            if description and not (ep.get("description") or "").strip():
                ep["description"] = description
            if articles and not ep.get("articles"):
                ep["articles"] = [
                    {
                        "title": a.get("title", ""),
                        "url": a.get("url", ""),
                        "category": a.get("category", ""),
                    }
                    for a in articles
                ]
            save_episodes_json(episodes_path, episodes)
            feed_xml = build_feed_xml(episodes)
            (docs_dir / "feed.xml").write_text(feed_xml, encoding="utf-8")
            logger.info("Updated episode %s with URL", date_str)
            return True
    return False


def append_episode_and_save_feed(
    docs_dir: Path,
    *,
    episode_date: date,
    title: str,
    description: str,
    url: str | None = None,
    length: int | None = None,
    duration_seconds: int | None = None,
    explicit: bool | None = None,
    episode_type: str = "full",
    articles: list[dict] | None = None,
) -> None:
    """
    Append a new episode to episodes.json and write feed.xml in docs_dir.

    url is optional: if omitted or empty, the episode is a placeholder (not included in feed
    until updated via update_episode_url, e.g. after running upload).
    duration_seconds, explicit, and episode_type are optional (feed uses channel default for explicit).
    If articles is provided, each dict should have title, url, and category;
    the episode description in the feed will include them grouped by category.
    """
    episodes_path = docs_dir / "_data" / "episodes.json"
    episodes = load_episodes_json(episodes_path)
    logger.info("Loaded %d existing episodes from %s", len(episodes), episodes_path)
    # pub_date = when the episode is published (today in UTC), not the news date (episode_date).
    # Backfilled episodes keep the day they would have been published (episode_date + 1).
    now_utc = datetime.now(timezone.utc)
    publish_day = min(
        date(now_utc.year, now_utc.month, now_utc.day),
        episode_date + timedelta(days=1),
    )
    pub_date = datetime(
        publish_day.year, publish_day.month, publish_day.day, 1, 0, 0, tzinfo=timezone.utc
    )
    new_ep = {
        "title": title,
        "description": description,
        "pub_date": pub_date.isoformat(),
        "url": (url or "").strip() or "",
        "length": length,
        "date": episode_date.isoformat(),
    }
    if duration_seconds is not None:
        new_ep["duration_seconds"] = duration_seconds
    if explicit is not None:
        new_ep["explicit"] = explicit
    if episode_type:
        new_ep["episode_type"] = episode_type
    if articles:
        new_ep["articles"] = [
            {
                "title": a.get("title", ""),
                "url": a.get("url", ""),
                "category": a.get("category", ""),
            }
            for a in articles
        ]
    # Keep newest-first order by news date (backfilled episodes go in their place, not on top).
    new_date = new_ep["date"]
    position = next(
        (i for i, ep in enumerate(episodes) if str(ep.get("date") or "") < new_date),
        len(episodes),
    )
    episodes.insert(position, new_ep)
    save_episodes_json(episodes_path, episodes)
    feed_xml = build_feed_xml(episodes)
    feed_path = docs_dir / "feed.xml"
    feed_path.write_text(feed_xml, encoding="utf-8")
    logger.info(
        "Appended episode %s; feed now has %d episodes (saved to %s)",
        title,
        len(episodes),
        feed_path,
    )
