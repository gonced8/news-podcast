"""
Daily news podcast pipeline: fetch news → generate audio (NotebookLM) → upload to Archive.org → update RSS.

Run with: python -m news_podcast.main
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

from news_podcast.archive_upload import (
    download_feed_artifacts,
    format_episode_archive_basename,
    get_item_id,
    upload_episode,
)
from news_podcast.audio import (
    generate_episode,
    get_audio_duration_seconds,
    get_audio_length_from_env,
)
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


def _episode_audio_path(episodes_dir: Path, feed_title: str, extension: str = ".m4a") -> Path:
    """Build a local audio filename that preserves the episode title tail.

    Example:
    2026-03-28 Mísseis carros elétricos e o novo tabuleiro
    -> episodes/2026-03-28_Mísseis_carros_elétricos_e_o_novo_tabuleiro.m4a
    """
    basename = format_episode_archive_basename(feed_title)
    return episodes_dir / f"{basename}{extension}"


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


def _get_target_date() -> date:
    """Previous day in Lisbon."""
    return get_previous_day_lisbon()


def collect_news_for_date(
    target_date: date,
    episodes_dir: Path,
) -> tuple[Path | None, list[dict] | None]:
    """
    Fetch news for target_date, decode Google News URLs, build the markdown document,
    and write episodes/news-{date}.md.
    Returns (markdown_path, articles_for_feed) or (None, None) if no articles.
    Article list has {"title", "url", "category"} per item (for the feed).
    """
    articles = fetch_articles_for_date(target_date)
    if not articles:
        return (None, None)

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
    episodes_dir = Path(episodes_dir)
    episodes_dir.mkdir(parents=True, exist_ok=True)
    md_path = episodes_dir / f"news-{target_date.isoformat()}.md"
    md_path.write_text(doc, encoding="utf-8")
    logger.info("Wrote %s (%d chars, %d articles)", md_path, len(doc), len(articles_for_feed))
    return (md_path, articles_for_feed)


def _episode_title_from_articles(target_date: date, articles_for_feed: list[dict]) -> str:
    """Build episode title: YYYY-MM-DD Topic (topic from first article title, truncated)."""
    if not articles_for_feed:
        return f"Notícias de {target_date.isoformat()}"
    first_title = (articles_for_feed[0].get("title") or "").strip()
    # Strip trailing " - Source" / " | Source"
    for sep in (" - ", " | "):
        if sep in first_title:
            first_title = first_title.split(sep)[0].strip()
    max_len = 50
    if len(first_title) > max_len:
        first_title = first_title[: max_len - 1].rsplit(" ", 1)[0].rstrip(".,;:")
    if not first_title:
        return f"Notícias de {target_date.isoformat()}"
    return f"{target_date.isoformat()} {first_title}"


def run(*, target_date_override: date | None = None, dry_run: bool = False) -> None:
    """Run the full pipeline (collect → audio → upload → add-episode)."""
    if dry_run:
        logger.info("Starting pipeline (dry-run: will skip audio, upload, feed append)")
    else:
        logger.info("Starting pipeline (news → NotebookLM → Archive.org → RSS)")
    target_date = target_date_override or _get_target_date()
    _log_configuration(target_date)
    out_dir = Path(__file__).resolve().parent.parent.parent
    episodes_dir = out_dir / "episodes"
    docs_dir = out_dir / "docs"

    logger.info("Downloading feed.xml and episodes.json from Internet Archive")
    download_feed_artifacts(docs_dir)

    md_path, articles_for_feed = collect_news_for_date(target_date, episodes_dir)
    if md_path is None or articles_for_feed is None:
        logger.error("No articles found for %s. Exiting.", target_date)
        sys.exit(1)

    if dry_run:
        logger.info(
            "Dry-run complete (skipped: audio, episode upload, append_episode_and_save_feed)"
        )
        return

    doc = md_path.read_text(encoding="utf-8")

    notebook_title = _episode_title_from_articles(target_date, articles_for_feed)
    initial_audio_path = episodes_dir / f"{target_date.isoformat()}.m4a"
    logger.info("Starting audio generation (NotebookLM)")
    audio_path, episode_title = generate_episode(
        doc,
        initial_audio_path,
        title=notebook_title,
    )
    # NotebookLM may return the artifact title without the date prefix; ensure feed title always has it
    date_prefix = f"{target_date.isoformat()} "
    feed_title = (
        episode_title
        if episode_title.strip().startswith(date_prefix)
        else f"{target_date.isoformat()} {episode_title.strip()}"
    )
    final_audio_path = _episode_audio_path(episodes_dir, feed_title, extension=audio_path.suffix or ".m4a")
    if audio_path != final_audio_path:
        final_audio_path.parent.mkdir(parents=True, exist_ok=True)
        audio_path.replace(final_audio_path)
        audio_path = final_audio_path
    size_mb = audio_path.stat().st_size / (1024 * 1024) if audio_path.exists() else 0
    logger.info("Audio saved to %s (%.2f MB)", audio_path, size_mb)

    remote_base = format_episode_archive_basename(feed_title)
    object_key = f"episodes/{remote_base}.m4a"
    logger.info("Uploading episode to Archive.org (item: %s)", object_key)
    url = upload_episode(audio_path, object_key)
    logger.info("Episode uploaded: %s", url)

    length = audio_path.stat().st_size if audio_path.exists() else None
    duration_seconds = get_audio_duration_seconds(audio_path) if audio_path.exists() else None
    append_episode_and_save_feed(
        docs_dir,
        episode_date=target_date,
        title=feed_title,
        description=f"Resumo das principais notícias do dia {target_date.isoformat()} (edição Portugal).",
        url=url,
        length=length,
        duration_seconds=duration_seconds,
        articles=articles_for_feed,
    )
    logger.info("Updated docs/feed.xml and docs/_data/episodes.json")
    logger.info("Pipeline complete")


if __name__ == "__main__":
    run()
