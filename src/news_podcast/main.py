"""
Daily news podcast pipeline: fetch news → generate audio (NotebookLM) → upload to Archive.org → update RSS.

Run with: python -m news_podcast.main

Optional env: DATE_OVERRIDE=YYYY-MM-DD to use a specific "previous day" (for testing).
"""

from __future__ import annotations

import logging
import os
import sys
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

# So RSS feed fetch logs (info/error) are visible when running the script
logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s: %(message)s",
)
# Reduce noise from notebooklm and HTTP libs
for _logger_name in ("notebooklm", "httpx", "httpcore"):
    logging.getLogger(_logger_name).setLevel(logging.WARNING)

# Load .env from repo root when present (local development)
_load_env = Path(__file__).resolve().parent.parent.parent / ".env"
if _load_env.exists():
    load_dotenv(_load_env)

from news_podcast.archive_upload import get_item_id, upload_episode
from news_podcast.audio import generate_episode, get_audio_length_from_env
from news_podcast.feed import append_episode_and_save_feed
from news_podcast.news import (
    Article,
    build_news_document,
    decode_article_urls,
    fetch_articles_for_date,
    get_max_articles_per_feed,
    get_previous_day_lisbon,
)

logger = logging.getLogger(__name__)


def _log_configuration(target_date: date) -> None:
    """Log the effective configuration used for this run."""
    logger.info(
        "Configuration: date=%s | episode_duration=%s | max_per_topic=%s | archive_item=%s | notebooklm_auth=%s",
        target_date,
        get_audio_length_from_env().name,
        get_max_articles_per_feed(),
        get_item_id(),
        (
            "env (NOTEBOOKLM_AUTH_JSON)"
            if os.environ.get("NOTEBOOKLM_AUTH_JSON")
            else "storage (~/.notebooklm)"
        ),
    )
    if os.environ.get("DATE_OVERRIDE"):
        logger.info("Configuration: DATE_OVERRIDE=%s", os.environ.get("DATE_OVERRIDE"))


def _get_target_date() -> date:
    """Previous day in Lisbon, or DATE_OVERRIDE if set."""
    override = os.environ.get("DATE_OVERRIDE")
    if override:
        return date.fromisoformat(override)
    return get_previous_day_lisbon()


def run() -> None:
    """Run the full pipeline."""
    logger.info("Starting pipeline (news → NotebookLM → Archive.org → RSS)")
    target_date = _get_target_date()
    _log_configuration(target_date)

    articles = fetch_articles_for_date(target_date)
    if not articles:
        logger.error("No articles found for %s. Exiting.", target_date)
        sys.exit(1)
    logger.info("Total unique articles for feed document: %d", len(articles))

    # Decode Google News URLs to publisher links once; use for both markdown and feed
    articles_for_feed = [
        {"title": a.title, "url": a.url, "category": a.source_feed} for a in articles
    ]
    logger.info(
        "Decoding Google News URLs to publisher links (%d articles)...", len(articles_for_feed)
    )
    articles_for_feed = decode_article_urls(articles_for_feed, interval=0.5)
    articles_with_decoded_urls = [
        Article(
            title=a.title,
            url=decoded["url"],
            description=a.description,
            published_at=a.published_at,
            source_feed=a.source_feed,
        )
        for a, decoded in zip(articles, articles_for_feed)
    ]

    doc = build_news_document(articles_with_decoded_urls, target_date)
    out_dir = Path(__file__).resolve().parent.parent.parent  # repo root (src/news_podcast -> repo)
    episodes_dir = out_dir / "episodes"
    episodes_dir.mkdir(parents=True, exist_ok=True)

    # Write the news document to a temp file for inspection (same content fed to NotebookLM)
    news_md_path = episodes_dir / f"news-{target_date.isoformat()}.md"
    news_md_path.write_text(doc, encoding="utf-8")
    logger.info("News document written to %s (%d chars)", news_md_path, len(doc))

    mp3_path = episodes_dir / f"{target_date.isoformat()}.mp3"
    logger.info("Starting audio generation (NotebookLM)")
    generate_episode(
        doc,
        mp3_path,
        title=f"Notícias de {target_date.isoformat()}",
    )
    size_mb = mp3_path.stat().st_size / (1024 * 1024) if mp3_path.exists() else 0
    logger.info("Audio saved to %s (%.2f MB)", mp3_path, size_mb)

    object_key = f"episodes/{target_date.isoformat()}.mp3"
    logger.info("Uploading episode to Archive.org (item: %s)", object_key)
    url = upload_episode(mp3_path, object_key)
    logger.info("Episode uploaded: %s", url)

    length = mp3_path.stat().st_size if mp3_path.exists() else None
    docs_dir = out_dir / "docs"
    append_episode_and_save_feed(
        docs_dir,
        episode_date=target_date,
        title=f"Notícias de {target_date.isoformat()}",
        description=f"Resumo das principais notícias do dia {target_date.isoformat()} (edição Portugal).",
        url=url,
        length=length,
        articles=articles_for_feed,
    )
    logger.info("Updated docs/feed.xml and docs/episodes.json")
    if os.environ.get("GITHUB_ACTIONS") and os.environ.get("GITHUB_TOKEN"):
        logger.info("CI: commit and push will be done by the workflow step")
    logger.info("Pipeline complete")


if __name__ == "__main__":
    run()
