"""
CLI for news-podcast: run the daily pipeline or upload a local file to Archive.org and the feed.

Usage:
  news-podcast                    # run full pipeline (default)
  news-podcast run                # same
  news-podcast upload FILE [options]   # upload local audio; filename used for remote name and default title
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from datetime import date, timedelta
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


def _parse_date_from_filename(path: Path) -> date | None:
    """If path looks like YYYY-MM-DD.mp3, return that date."""
    stem = path.stem
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", stem)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def cmd_upload(
    file_path: Path,
    episode_date: date,
    title: str,
    description: str,
    docs_dir: Path,
) -> None:
    """Upload a local audio file to Archive.org and append it to the feed and episodes list."""
    from news_podcast.archive_upload import upload_episode
    from news_podcast.feed import append_episode_and_save_feed

    if not file_path.exists():
        logger.error("File not found: %s", file_path)
        sys.exit(1)
    # Remote name: episodes/YYYY-MM-DD-<filename stem><ext> (keeps your filename)
    ext = file_path.suffix.lower() or ".mp3"
    object_key = f"episodes/{episode_date.isoformat()}-{file_path.stem}{ext}"
    logger.info("Uploading %s to Archive.org (key=%s)", file_path, object_key)
    url = upload_episode(file_path, object_key)
    length = file_path.stat().st_size

    append_episode_and_save_feed(
        docs_dir,
        episode_date=episode_date,
        title=title,
        description=description,
        url=url,
        length=length,
    )
    logger.info("Done. Episode added to feed: %s", url)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="news-podcast",
        description="Daily news podcast: run pipeline or upload a local file to Archive.org and the feed.",
    )
    subparsers = parser.add_subparsers(dest="command", help="Command")

    # run (default)
    run_parser = subparsers.add_parser(
        "run", help="Run the full pipeline (fetch news → NotebookLM → upload → RSS)"
    )
    run_parser.set_defaults(command="run")

    # upload
    upload_parser = subparsers.add_parser(
        "upload",
        help="Upload a local audio file to Archive.org and add it to the feed and episodes list",
    )
    upload_parser.add_argument(
        "file",
        type=Path,
        help="Path to the local audio file; remote name is episodes/YYYY-MM-DD-<stem><ext>, default title is 'YYYY-MM-DD <stem with _ as spaces>'",
    )
    upload_parser.add_argument(
        "--date",
        type=str,
        metavar="YYYY-MM-DD",
        help="Episode date (default: from filename if YYYY-MM-DD, else previous day)",
    )
    upload_parser.add_argument(
        "--title",
        type=str,
        help="Episode title (default: Notícias de YYYY-MM-DD)",
    )
    upload_parser.add_argument(
        "--description",
        type=str,
        help="Episode description (default: Resumo das principais notícias do dia ...)",
    )
    upload_parser.add_argument(
        "--docs-dir",
        type=Path,
        default=_REPO_ROOT / "docs",
        help="Directory containing feed.xml and episodes.json (default: repo docs/)",
    )

    args = parser.parse_args()

    # Default to "run" when no subcommand given (backward compatibility)
    if args.command is None:
        args.command = "run"

    if args.command == "run":
        from news_podcast.main import run

        run()
        return

    if args.command == "upload":
        file_path = args.file.resolve()
        if args.date:
            episode_date = date.fromisoformat(args.date)
        else:
            parsed = _parse_date_from_filename(file_path)
            episode_date = parsed if parsed is not None else (date.today() - timedelta(days=1))
            if parsed is None:
                logger.info(
                    "No YYYY-MM-DD in filename; using previous day as episode date: %s",
                    episode_date,
                )
        title = args.title or f"{episode_date.isoformat()} {file_path.stem.replace('_', ' ')}"
        description = args.description or (
            f"Resumo das principais notícias do dia {episode_date.isoformat()} (edição Portugal)."
        )
        docs_dir = args.docs_dir.resolve()
        cmd_upload(file_path, episode_date, title, description, docs_dir)
        return

    parser.print_help()
    sys.exit(1)


if __name__ == "__main__":
    main()
