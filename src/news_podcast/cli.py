"""
CLI for news-podcast: run the full pipeline or individual steps.

Commands:
  run                 Full pipeline (collect → audio → upload → add-episode).
  publish             Upload docs/feed.xml and docs/_data/episodes.json to Internet Archive.
  collect             Fetch news, decode links, write markdown and articles JSON.
  audio               Generate audio from a markdown file (NotebookLM).
  upload              Upload a local audio file to Archive.org and add/update the episode in the feed.
  add-episode         Add an episode to the list only (no upload). Omit --url to add a placeholder; run upload later to set URL.
  backfill-durations  Fill duration_seconds for episodes that have a URL but no duration, using local files in audios dir.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

# Repo root (src/news_podcast -> repo)
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if (_REPO_ROOT / ".env").exists():
    load_dotenv(_REPO_ROOT / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s: %(message)s",
)
# Reduce noise from notebooklm and HTTP libs
for _logger_name in ("notebooklm", "httpx", "httpcore"):
    logging.getLogger(_logger_name).setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


def _parse_duration_to_seconds(value: str) -> int | None:
    """Parse duration from seconds (e.g. 300) or MM:SS / H:MM:SS (e.g. 5:30, 1:05:30). Returns None if invalid."""
    value = (value or "").strip()
    if not value:
        return None
    if value.isdigit():
        return int(value)
    parts = value.split(":")
    if len(parts) == 2:
        try:
            m, s = int(parts[0]), int(parts[1])
            if m < 0 or s < 0 or s >= 60:
                return None
            return m * 60 + s
        except ValueError:
            return None
    if len(parts) == 3:
        try:
            h, m, s = int(parts[0]), int(parts[1]), int(parts[2])
            if h < 0 or m < 0 or m >= 60 or s < 0 or s >= 60:
                return None
            return h * 3600 + m * 60 + s
        except ValueError:
            return None
    return None


def _parse_date_from_filename(path: Path) -> date | None:
    """Return date from filename prefix (YYYY-MM-DD) when present."""
    stem = path.stem
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:$|[-_ ])", stem)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def _stem_without_date_prefix(stem: str) -> str:
    """Remove leading YYYY-MM-DD separator from a stem, if present."""
    return re.sub(r"^\d{4}-\d{2}-\d{2}[-_ ]*", "", stem).strip()


def _load_episode_meta(episodes_dir: Path, episode_date: date) -> dict | None:
    """Load sidecar JSON written by `news-podcast audio --date` (lossless feed_title)."""
    meta_path = episodes_dir / f"{episode_date.isoformat()}.meta.json"
    if not meta_path.exists():
        return None
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (json.JSONDecodeError, OSError):
        return None


def _title_from_audio_filename(episode_date: date, file_path: Path) -> str | None:
    """Build episode title from local audio filename when it carries a meaningful tail.

    Examples:
    - 2026-03-28_Mísseis_carros_elétricos_e_o_novo_tabuleiro.m4a
      -> 2026-03-28 Mísseis carros elétricos e o novo tabuleiro
    - 2026-03-28.m4a -> None (no tail)
    """
    tail = _stem_without_date_prefix(file_path.stem)
    if not tail:
        return None
    cleaned_tail = re.sub(r"[_\s]+", " ", tail).strip(" -_.,;:")
    if not cleaned_tail:
        return None
    return f"{episode_date.isoformat()} {cleaned_tail}"


def _default_episodes_dir() -> Path:
    """Default episodes dir: ./episodes relative to cwd (run from repo root)."""
    return Path.cwd() / "episodes"


def _default_docs_dir() -> Path:
    """Default docs dir: ./docs relative to cwd (run from repo root)."""
    return Path.cwd() / "docs"


def _default_audios_dir() -> Path:
    """Default audios dir: ./audios relative to cwd (run from repo root)."""
    return Path.cwd() / "audios"


def _get_target_date(date_str: str | None) -> date:
    """Previous day in Lisbon, or date_str if provided."""
    if date_str:
        return date.fromisoformat(date_str)
    from news_podcast.news import get_previous_day_lisbon

    return get_previous_day_lisbon()


def _load_episode_articles(
    episode_date: date,
    episodes_dir: Path,
    articles_json_path: Path | None = None,
) -> list[dict] | None:
    """
    Load rich-episode article metadata from episodes/news-YYYY-MM-DD.md.

    Priority:
    1) episodes/news-YYYY-MM-DD.md
    2) explicit --articles-json path (legacy fallback)
    """
    md_path = episodes_dir / f"news-{episode_date.isoformat()}.md"
    if md_path.exists():
        text = md_path.read_text(encoding="utf-8")
        lines = text.splitlines()
        articles: list[dict] = []
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if not line.startswith("## "):
                i += 1
                continue
            raw_title = line[3:].strip()
            title = re.sub(r"^\d+\.\s+", "", raw_title).strip()
            category = ""
            url = ""
            j = i + 1
            while j < len(lines):
                probe = lines[j].strip()
                if probe.startswith("## "):
                    break
                if probe.startswith("**Tópico:**"):
                    category = probe.replace("**Tópico:**", "", 1).strip()
                elif probe.startswith("Fonte:"):
                    url = probe.replace("Fonte:", "", 1).strip()
                j += 1
            if title:
                articles.append(
                    {
                        "title": title,
                        "url": url,
                        "category": category,
                    }
                )
            i = j
        if articles:
            logger.info("Loaded rich description articles from %s", md_path)
            return articles

    # Legacy fallback for old workflows
    if articles_json_path and articles_json_path.exists():
        try:
            articles = json.loads(articles_json_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            logger.warning("Invalid articles JSON: %s", articles_json_path)
            return None
        if not isinstance(articles, list):
            logger.warning("Articles JSON is not a list: %s", articles_json_path)
            return None
        logger.info("Loaded rich description articles from %s", articles_json_path)
        return articles
    return None


# --- collect ---------------------------------------------------------------


def cmd_collect(episode_date: date, episodes_dir: Path) -> None:
    """Fetch news, decode links, write markdown (episodes/news-{date}.md)."""
    from news_podcast.main import collect_news_for_date

    md_path, _articles = collect_news_for_date(episode_date, episodes_dir)
    if md_path is None or _articles is None:
        logger.error("No articles found for %s.", episode_date)
        sys.exit(1)
    logger.info("Wrote %s", md_path)


# --- audio -----------------------------------------------------------------


def cmd_audio(
    input_path: Path | None,
    output_path: Path | None,
    episode_date: date | None,
    episodes_dir: Path,
    *,
    explicit_output: bool = False,
) -> None:
    """Generate audio from a markdown file using NotebookLM."""
    from news_podcast.audio import generate_episode
    from news_podcast.main import _episode_audio_path, _episode_title_from_articles

    if episode_date is not None:
        in_path = input_path or (episodes_dir / f"news-{episode_date.isoformat()}.md")
        # Match full pipeline (main.run): m4a path and Notebook title from collected articles.
        out_path = output_path or (episodes_dir / f"{episode_date.isoformat()}.m4a")
    else:
        if not input_path or not input_path.exists():
            logger.error("Need --input PATH or --date YYYY-MM-DD.")
            sys.exit(1)
        in_path = input_path
        out_path = output_path or (episodes_dir / f"{in_path.stem.replace('news-', '')}.m4a")

    if not in_path.exists():
        logger.error("Input file not found: %s", in_path)
        sys.exit(1)
    doc = in_path.read_text(encoding="utf-8")
    if episode_date is not None:
        articles = _load_episode_articles(
            episode_date=episode_date,
            episodes_dir=episodes_dir,
            articles_json_path=None,
        ) or []
        title = _episode_title_from_articles(episode_date, articles)
    else:
        title = f"Notícias de {in_path.stem.replace('news-', '')}"
    logger.info("Generating audio from %s -> %s", in_path, out_path)
    audio_path, artifact_title = generate_episode(doc, out_path, title=title)

    if episode_date is not None and not explicit_output:
        date_prefix = f"{episode_date.isoformat()} "
        feed_title = (
            artifact_title
            if artifact_title.strip().startswith(date_prefix)
            else f"{episode_date.isoformat()} {artifact_title.strip()}"
        )
        final_audio_path = _episode_audio_path(
            episodes_dir, feed_title, extension=audio_path.suffix or ".m4a"
        )
        if audio_path != final_audio_path:
            final_audio_path.parent.mkdir(parents=True, exist_ok=True)
            audio_path.replace(final_audio_path)
            audio_path = final_audio_path
        meta_path = episodes_dir / f"{episode_date.isoformat()}.meta.json"
        meta_path.write_text(
            json.dumps(
                {"feed_title": feed_title, "audio_file": audio_path.name},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        logger.info("Wrote episode metadata %s", meta_path)

    logger.info("Saved %s (%.2f MB)", audio_path, audio_path.stat().st_size / (1024 * 1024))


# --- upload (upload to Archive.org and add/update episode in feed) ----------


def cmd_upload(
    file_path: Path,
    episode_date: date,
    object_key_override: str | None,
    docs_dir: Path,
    episodes_dir: Path,
) -> None:
    """Upload a local audio file to Archive.org and add or update the episode in the feed."""
    from news_podcast.archive_upload import format_episode_archive_basename, upload_episode
    from news_podcast.audio import get_audio_duration_seconds
    from news_podcast.feed import append_episode_and_save_feed, update_episode_url
    from news_podcast.main import _episode_title_from_articles

    if not file_path.exists():
        logger.error("File not found: %s", file_path)
        sys.exit(1)
    duration_seconds = get_audio_duration_seconds(file_path)
    ext = file_path.suffix.lower() or ".mp3"
    if object_key_override:
        object_key = object_key_override
    else:
        tail = _stem_without_date_prefix(file_path.stem).strip()
        base = f"{episode_date.isoformat()}_{tail}" if tail else episode_date.isoformat()
        object_key = f"episodes/{format_episode_archive_basename(base)}{ext}"
    logger.info("Uploading %s to Archive.org (key=%s)", file_path, object_key)
    url = upload_episode(file_path, object_key)
    length = file_path.stat().st_size
    logger.info("URL: %s", url)
    articles = _load_episode_articles(
        episode_date=episode_date,
        episodes_dir=episodes_dir,
        articles_json_path=None,
    )
    meta = _load_episode_meta(episodes_dir, episode_date)
    feed_from_meta = (meta or {}).get("feed_title")
    if isinstance(feed_from_meta, str) and feed_from_meta.strip():
        title = feed_from_meta.strip()
    else:
        title = _title_from_audio_filename(episode_date, file_path) or _episode_title_from_articles(
            episode_date, articles or []
        )
    description = (
        f"Resumo das principais notícias do dia {episode_date.isoformat()} (edição Portugal)."
    )

    updated = update_episode_url(
        docs_dir,
        episode_date,
        url,
        length,
        duration_seconds=duration_seconds,
        title=title,
        description=description,
        articles=articles,
    )
    if not updated:
        append_episode_and_save_feed(
            docs_dir,
            episode_date=episode_date,
            title=title,
            description=description,
            url=url,
            length=length,
            duration_seconds=duration_seconds,
            articles=articles,
        )
        logger.info("Episode added to feed: %s", url)


# --- add-episode (only add to list; no upload) -----------------------------


def cmd_add_episode(
    file_path: Path | None,
    url: str | None,
    episode_date: date,
    title: str,
    description: str,
    length: int | None,
    duration_str: str | None,
    articles_json_path: Path | None,
    episodes_dir: Path,
    docs_dir: Path,
) -> None:
    """Add an episode to docs/_data/episodes.json and feed.xml. Does not upload; use upload command to set URL later if omitted."""
    from news_podcast.audio import get_audio_duration_seconds
    from news_podcast.feed import append_episode_and_save_feed

    duration_seconds: int | None = None
    if file_path and file_path.exists():
        duration_seconds = get_audio_duration_seconds(file_path)
        if length is None:
            length = file_path.stat().st_size
    elif duration_str:
        duration_seconds = _parse_duration_to_seconds(duration_str)
        if duration_seconds is None:
            logger.warning("Invalid --duration %r; ignoring.", duration_str)

    articles = _load_episode_articles(
        episode_date=episode_date,
        episodes_dir=episodes_dir,
        articles_json_path=articles_json_path,
    )
    append_episode_and_save_feed(
        docs_dir,
        episode_date=episode_date,
        title=title,
        description=description,
        url=url or None,
        length=length,
        duration_seconds=duration_seconds,
        articles=articles,
    )
    if url:
        logger.info("Episode added to feed: %s", url)
    else:
        logger.info("Episode added (no URL yet); run upload to set URL later.")


def cmd_publish(feed_path: Path, episodes_path: Path, target: str = "all") -> None:
    """Upload one or both feed artifacts to the Archive.org item."""
    from news_podcast.archive_upload import reconcile_feed_artifacts, upload_feed_files

    preferred_date = (os.environ.get("EPISODE_DATE") or "").strip() or None
    reconcile_feed_artifacts(
        feed_path,
        episodes_path,
        prefer_local_date=preferred_date,
    )
    upload_feed_files(feed_path, episodes_path, target=target)
    logger.info("Published target=%s to Internet Archive", target)


def cmd_backfill_durations(audios_dir: Path, docs_dir: Path) -> None:
    """Set duration_seconds from local audio files for episodes that have a URL but no duration."""
    from news_podcast.audio import get_audio_duration_seconds
    from news_podcast.feed import build_feed_xml, load_episodes_json, save_episodes_json

    episodes_path = docs_dir / "_data" / "episodes.json"
    episodes = load_episodes_json(episodes_path)
    if not episodes:
        logger.info("No episodes in %s", episodes_path)
        return

    audio_suffixes = {".mp3", ".m4a", ".wav", ".aac", ".ogg"}
    changed = False
    for ep in episodes:
        if not (ep.get("url") or "").strip():
            continue
        if ep.get("duration_seconds") is not None:
            continue
        date_str = ep.get("date")
        if not date_str or not isinstance(date_str, str):
            continue

        audio_path: Path | None = None
        for suf in sorted(audio_suffixes):
            candidate = audios_dir / f"{date_str}{suf}"
            if candidate.is_file():
                audio_path = candidate
                break
        if audio_path is None:
            for p in sorted(audios_dir.glob(f"{date_str}*")):
                if p.is_file() and p.suffix.lower() in audio_suffixes:
                    audio_path = p
                    break

        if audio_path is None:
            logger.warning(
                "No local audio for episode %s under %s; skipping.",
                date_str,
                audios_dir,
            )
            continue

        secs = get_audio_duration_seconds(audio_path)
        if secs is None:
            logger.warning("Could not read duration for %s", audio_path)
            continue
        ep["duration_seconds"] = secs
        changed = True
        logger.info("Set duration_seconds=%d for %s from %s", secs, date_str, audio_path)

    if not changed:
        logger.info("No episodes needed duration backfill.")
        return

    save_episodes_json(episodes_path, episodes)
    feed_xml = build_feed_xml(episodes)
    (docs_dir / "feed.xml").write_text(feed_xml, encoding="utf-8")
    logger.info("Updated %s and feed.xml", episodes_path)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="news-podcast",
        description="Daily news podcast: run full pipeline, publish feed to Archive.org, or individual steps.",
    )
    subparsers = parser.add_subparsers(dest="command", help="Command")

    # run (default)
    run_parser = subparsers.add_parser(
        "run",
        help="Run the full pipeline (collect → audio → upload → add-episode)",
    )
    run_parser.add_argument(
        "--date",
        type=str,
        metavar="YYYY-MM-DD",
        help="Target episode date (default: previous day in Lisbon)",
    )
    run_parser.add_argument(
        "--dry-run",
        "-n",
        action="store_true",
        help="Download feed from IA and collect news only; skip audio, upload, and feed updates",
    )
    run_parser.set_defaults(command="run")

    publish_parser = subparsers.add_parser(
        "publish",
        help="Upload feed.xml and episodes.json to Internet Archive (same paths as CI after format)",
    )
    publish_parser.add_argument(
        "--feed",
        type=Path,
        default=None,
        metavar="PATH",
        help="Path to feed.xml (default: ./docs/feed.xml)",
    )
    publish_parser.add_argument(
        "--episodes",
        type=Path,
        default=None,
        metavar="PATH",
        help="Path to episodes.json (default: ./docs/_data/episodes.json)",
    )
    publish_parser.add_argument(
        "--target",
        choices=("episodes", "feed", "all"),
        default="all",
        help="Publish episodes.json, feed.xml, or both in that order (default: all)",
    )

    # collect
    collect_parser = subparsers.add_parser(
        "collect",
        help="Fetch news, decode Google News links, write markdown and articles JSON",
    )
    collect_parser.add_argument(
        "--date",
        type=str,
        metavar="YYYY-MM-DD",
        help="Date for news (default: previous day in Lisbon)",
    )
    collect_parser.add_argument(
        "--episodes-dir",
        type=Path,
        default=None,
        help="Output directory for news-{date}.md (default: ./episodes in cwd)",
    )

    # audio
    audio_parser = subparsers.add_parser(
        "audio",
        help="Generate audio from a markdown file (NotebookLM)",
    )
    audio_parser.add_argument(
        "--input",
        type=Path,
        metavar="PATH",
        help="Path to news markdown (default: episodes/news-{date}.md when --date given)",
    )
    audio_parser.add_argument(
        "--output",
        type=Path,
        metavar="PATH",
        help="Path for output audio (default: episodes/{date}.m4a, then renamed to episodes/{date}_{slug}.m4a when using --date)",
    )
    audio_parser.add_argument(
        "--date",
        type=str,
        metavar="YYYY-MM-DD",
        help="Episode date to derive input/output paths from episodes dir",
    )
    audio_parser.add_argument(
        "--episodes-dir",
        type=Path,
        default=None,
        help="Episodes directory (default: ./episodes in cwd)",
    )

    # upload (upload to Archive.org and add/update episode in feed)
    upload_parser = subparsers.add_parser(
        "upload",
        help="Upload a local audio file to Archive.org and add or update the episode in the feed",
    )
    upload_parser.add_argument(
        "file",
        type=Path,
        help="Path to the local audio file",
    )
    upload_parser.add_argument(
        "--date",
        type=str,
        metavar="YYYY-MM-DD",
        help="Episode date for remote path and feed (default: from filename or previous day)",
    )
    upload_parser.add_argument(
        "--object-key",
        type=str,
        metavar="KEY",
        help="Override full Archive.org object key (e.g. episodes/2026-02-26.mp3)",
    )
    upload_parser.add_argument(
        "--docs-dir",
        type=Path,
        default=None,
        help="Directory containing feed.xml and _data/episodes.json (default: ./docs in cwd)",
    )
    upload_parser.add_argument(
        "--episodes-dir",
        type=Path,
        default=None,
        help="Episodes directory (for news-*.md and *.meta.json; default: ./episodes in cwd)",
    )

    # add-episode (only add to list; no upload; optional url)
    add_ep_parser = subparsers.add_parser(
        "add-episode",
        help="Add an episode to the list (no upload). Use file to derive name/date, or --url to add with URL; omit URL to add a placeholder and run upload later.",
    )
    add_ep_parser.add_argument(
        "file",
        type=Path,
        nargs="?",
        default=None,
        help="Path to audio file (used only to derive title/date; not uploaded)",
    )
    add_ep_parser.add_argument(
        "--url",
        type=str,
        help="Enclosure URL (optional; omit to add placeholder and set URL later with upload)",
    )
    add_ep_parser.add_argument(
        "--date",
        type=str,
        metavar="YYYY-MM-DD",
        help="Episode date (default: from filename if YYYY-MM-DD, else previous day when file given; required when no file)",
    )
    add_ep_parser.add_argument(
        "--title",
        type=str,
        help="Episode title (default: YYYY-MM-DD <filename stem> when file given; required when no file)",
    )
    add_ep_parser.add_argument(
        "--description",
        type=str,
        default=None,
        help="Episode description (default: Resumo das principais notícias do dia YYYY-MM-DD (edição Portugal).)",
    )
    add_ep_parser.add_argument(
        "--length",
        type=int,
        metavar="BYTES",
        help="Enclosure length in bytes (optional when --url is set)",
    )
    add_ep_parser.add_argument(
        "--duration",
        type=str,
        metavar="SECONDS|MM:SS|H:MM:SS",
        help="Episode duration in seconds or MM:SS / H:MM:SS (for URL-only adds; derived from file when file given)",
    )
    add_ep_parser.add_argument(
        "--articles-json",
        type=Path,
        metavar="PATH",
        help="Legacy fallback path to articles JSON (optional; rich description is loaded from episodes/news-YYYY-MM-DD.md by default)",
    )
    add_ep_parser.add_argument(
        "--docs-dir",
        type=Path,
        default=None,
        help="Directory containing feed.xml and _data/episodes.json (default: ./docs in cwd)",
    )

    # backfill-durations
    backfill_parser = subparsers.add_parser(
        "backfill-durations",
        help="Fill duration_seconds for episodes that have URL but no duration, using local audio files",
    )
    backfill_parser.add_argument(
        "--audios-dir",
        type=Path,
        default=None,
        help="Directory containing local audio files (default: ./audios in cwd)",
    )
    backfill_parser.add_argument(
        "--docs-dir",
        type=Path,
        default=None,
        help="Directory containing _data/episodes.json and feed.xml (default: ./docs in cwd)",
    )

    args = parser.parse_args()

    # Default to "run" when no subcommand given
    if args.command is None:
        args.command = "run"

    if args.command == "run":
        from news_podcast.main import run

        target_date = date.fromisoformat(args.date) if getattr(args, "date", None) else None
        dry_run = bool(getattr(args, "dry_run", False))
        run(target_date_override=target_date, dry_run=dry_run)
        return

    if args.command == "publish":
        docs = _default_docs_dir().resolve()
        feed_path = (args.feed or (docs / "feed.xml")).resolve()
        episodes_path = (args.episodes or (docs / "_data" / "episodes.json")).resolve()
        cmd_publish(feed_path, episodes_path, target=args.target)
        return

    if args.command == "collect":
        episode_date = _get_target_date(getattr(args, "date", None))
        episodes_dir = getattr(args, "episodes_dir", None) or _default_episodes_dir()
        cmd_collect(episode_date, episodes_dir.resolve())
        return

    if args.command == "audio":
        episode_date = date.fromisoformat(args.date) if getattr(args, "date", None) else None
        episodes_dir = (getattr(args, "episodes_dir", None) or _default_episodes_dir()).resolve()
        in_path = args.input.resolve() if getattr(args, "input", None) else None
        out_path = args.output.resolve() if getattr(args, "output", None) else None
        explicit_output = getattr(args, "output", None) is not None
        cmd_audio(in_path, out_path, episode_date, episodes_dir, explicit_output=explicit_output)
        return

    if args.command == "upload":
        file_path = args.file.resolve()
        if args.date:
            episode_date = date.fromisoformat(args.date)
        else:
            parsed = _parse_date_from_filename(file_path)
            episode_date = parsed if parsed is not None else _get_target_date(None)
        object_key = getattr(args, "object_key", None)
        docs_dir = (getattr(args, "docs_dir", None) or _default_docs_dir()).resolve()
        episodes_dir = (getattr(args, "episodes_dir", None) or _default_episodes_dir()).resolve()
        cmd_upload(file_path, episode_date, object_key, docs_dir, episodes_dir)
        return

    if args.command == "add-episode":
        file_path = args.file.resolve() if args.file else None
        url = getattr(args, "url", None)
        if file_path is not None:
            if args.date:
                ep_date = date.fromisoformat(args.date)
            else:
                parsed = _parse_date_from_filename(file_path)
                ep_date = parsed if parsed is not None else _get_target_date(None)
            display_tail = _stem_without_date_prefix(file_path.stem).replace("_", " ").strip()
            title = args.title or (
                f"{ep_date.isoformat()} {display_tail}" if display_tail else ep_date.isoformat()
            )
        else:
            if not args.date or not args.title:
                logger.error("When no file is given, both --date and --title are required.")
                sys.exit(1)
            ep_date = date.fromisoformat(args.date)
            title = args.title
        description = args.description or (
            f"Resumo das principais notícias do dia {ep_date.isoformat()} (edição Portugal)."
        )
        docs_dir = (args.docs_dir or _default_docs_dir()).resolve()
        episodes_dir = _default_episodes_dir().resolve()
        articles_path = getattr(args, "articles_json", None)
        duration_str = getattr(args, "duration", None)
        cmd_add_episode(
            file_path=file_path,
            url=url,
            episode_date=ep_date,
            title=title,
            description=description,
            length=getattr(args, "length", None),
            duration_str=duration_str,
            articles_json_path=Path(articles_path).resolve() if articles_path else None,
            episodes_dir=episodes_dir,
            docs_dir=docs_dir,
        )
        return

    if args.command == "backfill-durations":
        audios_dir = (getattr(args, "audios_dir", None) or _default_audios_dir()).resolve()
        docs_dir = (getattr(args, "docs_dir", None) or _default_docs_dir()).resolve()
        cmd_backfill_durations(audios_dir, docs_dir)
        return

    parser.print_help()
    sys.exit(1)


if __name__ == "__main__":
    main()
