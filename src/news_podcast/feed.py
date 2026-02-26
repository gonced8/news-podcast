"""Podcast RSS feed generation and episode list management."""

from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime
from pathlib import Path
from xml.etree import ElementTree as ET

logger = logging.getLogger(__name__)

FEED_TITLE = "Notícias do Dia"
FEED_DESCRIPTION = "Resumo diário das principais notícias (edição Portugal), em formato podcast com dois apresentadores."
FEED_LINK = "https://news-podcast.goncaloraposo.com"
FEED_IMAGE = f"{FEED_LINK}/artwork.png"
FEED_LANGUAGE = "pt-pt"


def _enclosure_type_from_url(url: str) -> str:
    """Return MIME type for enclosure from URL path (e.g. .m4a -> audio/mp4)."""
    path = url.split("?")[0].lower()
    if path.endswith(".m4a"):
        return "audio/mp4"
    if path.endswith(".mp3"):
        return "audio/mpeg"
    return "audio/mpeg"


def build_rss_item(
    title: str,
    description: str,
    pub_date: datetime,
    enclosure_url: str,
    enclosure_length: int | None = None,
    guid: str | None = None,
) -> ET.Element:
    """Build a single <item> for the RSS channel."""
    item = ET.Element("item")
    ET.SubElement(item, "title").text = title
    ET.SubElement(item, "description").text = description
    ET.SubElement(item, "pubDate").text = pub_date.strftime("%a, %d %b %Y %H:%M:%S %z")
    enc_type = _enclosure_type_from_url(enclosure_url)
    enc = ET.SubElement(item, "enclosure", attrib={"url": enclosure_url, "type": enc_type})
    if enclosure_length is not None:
        enc.set("length", str(enclosure_length))
    # guid: unique id for the episode (RSS 2.0); we use enclosure URL so clients can deduplicate
    ET.SubElement(item, "guid", attrib={"isPermaLink": "true"}).text = (
        guid if guid is not None else enclosure_url
    )
    return item


def build_feed_xml(episodes: list[dict]) -> str:
    """
    Build RSS 2.0 / iTunes-compatible feed XML.

    Each episode dict should have: title, description, pub_date (datetime or ISO str), url, length (optional).
    guid in RSS is derived from url when not present (so clients can deduplicate episodes).
    """
    root = ET.Element("rss", attrib={"version": "2.0"})
    root.set("xmlns:itunes", "http://www.itunes.com/dtds/podcast-1.0.dtd")
    channel = ET.SubElement(root, "channel")
    ET.SubElement(channel, "title").text = FEED_TITLE
    ET.SubElement(channel, "description").text = FEED_DESCRIPTION
    ET.SubElement(channel, "link").text = FEED_LINK
    ET.SubElement(channel, "language").text = FEED_LANGUAGE
    img = ET.SubElement(channel, "itunes:image", attrib={"href": FEED_IMAGE})
    # Author and email required by Spotify/Apple for verification and display
    feed_email = os.environ.get("FEED_EMAIL", "").strip()
    feed_author = os.environ.get("FEED_AUTHOR", "").strip() or FEED_TITLE
    ET.SubElement(channel, "itunes:author").text = feed_author
    if feed_email:
        ET.SubElement(channel, "managingEditor").text = feed_email
        owner = ET.SubElement(channel, "itunes:owner")
        ET.SubElement(owner, "itunes:name").text = feed_author
        ET.SubElement(owner, "itunes:email").text = feed_email
    ET.SubElement(channel, "lastBuildDate").text = datetime.utcnow().strftime(
        "%a, %d %b %Y %H:%M:%S +0000"
    )
    for ep in episodes:
        pub = ep.get("pub_date")
        if isinstance(pub, str):
            pub = datetime.fromisoformat(pub.replace("Z", "+00:00"))
        item = build_rss_item(
            title=ep["title"],
            description=ep.get("description", ""),
            pub_date=pub,
            enclosure_url=ep["url"],
            enclosure_length=ep.get("length"),
            guid=ep.get("guid"),
        )
        channel.append(item)
    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    return ET.tostring(
        root,
        encoding="unicode",
        default_namespace="",
        method="xml",
    )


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


def append_episode_and_save_feed(
    docs_dir: Path,
    *,
    episode_date: date,
    title: str,
    description: str,
    url: str,
    length: int | None = None,
) -> None:
    """
    Append a new episode to episodes.json and write feed.xml in docs_dir.
    """
    episodes_path = docs_dir / "episodes.json"
    episodes = load_episodes_json(episodes_path)
    logger.info("Loaded %d existing episodes from %s", len(episodes), episodes_path)
    pub_date = datetime(episode_date.year, episode_date.month, episode_date.day, 1, 0, 0)
    new_ep = {
        "title": title,
        "description": description,
        "pub_date": pub_date.isoformat(),
        "url": url,
        "length": length,
        "date": episode_date.isoformat(),
    }
    episodes.insert(0, new_ep)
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
