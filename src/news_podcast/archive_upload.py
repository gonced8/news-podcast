"""Upload episode MP3 to Archive.org and return public URL.

Archive.org offers free, unlimited storage and bandwidth. Get IA-S3 credentials
at https://archive.org/account/s3.php and set ARCHIVE_ACCESS_KEY and ARCHIVE_SECRET_KEY
(or use ia configure for local ~/.config/ia.ini).
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

import requests
from internetarchive import upload as ia_upload

logger = logging.getLogger(__name__)

# Default item identifier for the podcast (one item = one show, many episode files)
DEFAULT_ITEM_ID = "news-podcast-gonced8"
BASE_URL = "https://archive.org/download"


def get_item_id() -> str:
    """Return the Archive.org item identifier from env or default."""
    return os.environ.get("ARCHIVE_ITEM_ID", DEFAULT_ITEM_ID).strip() or DEFAULT_ITEM_ID


def _slugify_episode_title_tail(rest: str) -> str:
    """Turn a title fragment into a safe underscore-separated slug (commas kept)."""
    s = (rest or "").strip()
    s = re.sub(r'[/\\:*?"<>|]', "_", s)
    s = re.sub(r"\s+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s


def format_episode_archive_basename(feed_title: str, max_len: int = 120) -> str:
    """
    Basename for episode audio on Archive.org, e.g. 2026-02-26_Biomassa,_Seguro_e_o_crash_da_Nvidia.

    Expects a leading ISO date (YYYY-MM-DD), then a title separated by space or underscore.
    """
    t = (feed_title or "").strip()
    m = re.match(r"^(\d{4}-\d{2}-\d{2})(?:[\s_]+(.*))?$", t)
    if not m:
        base = _slugify_episode_title_tail(t) or "episode"
    else:
        date_part = m.group(1)
        rest = (m.group(2) or "").strip()
        base = f"{date_part}_{_slugify_episode_title_tail(rest)}" if rest else date_part

    if len(base) > max_len:
        cut = base[:max_len]
        u = cut.rfind("_")
        # Prefer cutting at an underscore after the date (YYYY-MM-DD = 10 chars)
        if u >= 10:
            cut = cut[:u]
        base = cut.rstrip("_")
    return base or "episode"


def _artifact_urls() -> tuple[str, str]:
    item_id = get_item_id()
    base = f"{BASE_URL}/{item_id}"
    return f"{base}/feed.xml", f"{base}/episodes.json"


def download_feed_artifacts(docs_dir: Path) -> None:
    """
    Download feed.xml and episodes.json from the Archive item into docs_dir.

    Writes docs_dir/feed.xml and docs_dir/_data/episodes.json.
    Raises RuntimeError with bootstrap hints on 404.
    """
    docs_dir = Path(docs_dir)
    feed_url, json_url = _artifact_urls()
    docs_dir.mkdir(parents=True, exist_ok=True)
    data_dir = docs_dir / "_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    feed_dest = docs_dir / "feed.xml"
    json_dest = data_dir / "episodes.json"

    r_feed = requests.get(feed_url, timeout=120)
    if r_feed.status_code == 404:
        raise RuntimeError(
            "No feed.xml on Internet Archive yet. Create minimal docs/feed.xml and "
            "docs/_data/episodes.json (episodes list can be []), then run:\n"
            "  news-podcast publish"
        )
    r_feed.raise_for_status()
    feed_dest.write_text(r_feed.text, encoding="utf-8")
    logger.info("Downloaded %s -> %s", feed_url, feed_dest)

    r_json = requests.get(json_url, timeout=120)
    if r_json.status_code == 404:
        raise RuntimeError(
            "No episodes.json on Internet Archive yet. Create minimal docs/_data/episodes.json "
            "(e.g. []) and docs/feed.xml, then run:\n"
            "  news-podcast publish"
        )
    r_json.raise_for_status()
    try:
        data = r_json.json()
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Invalid JSON from {json_url}: {e}") from e
    if not isinstance(data, list):
        raise RuntimeError("episodes.json from Archive must be a JSON array")
    json_dest.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    logger.info("Downloaded %s -> %s", json_url, json_dest)


def upload_feed_files(feed_path: Path, episodes_path: Path) -> None:
    """Upload feed.xml and episodes.json to the configured Archive.org item."""
    feed_path = Path(feed_path)
    episodes_path = Path(episodes_path)
    if not feed_path.is_file():
        raise FileNotFoundError(feed_path)
    if not episodes_path.is_file():
        raise FileNotFoundError(episodes_path)
    item_id = get_item_id()
    access_key = os.environ.get("ARCHIVE_ACCESS_KEY")
    secret_key = os.environ.get("ARCHIVE_SECRET_KEY")
    kwargs = {
        "feed.xml": str(feed_path),
        "episodes.json": str(episodes_path),
    }
    logger.info("Uploading feed.xml and episodes.json to Archive.org item=%s", item_id)
    r = ia_upload(
        item_id,
        kwargs,
        access_key=access_key,
        secret_key=secret_key,
    )
    if r and len(r) > 0:
        code = getattr(r[0], "status_code", None)
        if code is not None and code not in (200, 201):
            logger.error("Archive.org upload failed: status_code=%s response=%s", code, r)
            raise RuntimeError(f"Archive.org upload failed: {r}")
    logger.info("Published feed artifacts to %s/%s", BASE_URL, item_id)


def upload_episode(
    local_path: str | Path,
    object_key: str,
) -> str:
    """
    Upload a file to Archive.org and return its public URL.

    object_key should be like "episodes/YYYY-MM-DD.mp3" or "YYYY-MM-DD.mp3".
    Files are stored under a single item (podcast show); the public URL is
    https://archive.org/download/<item_id>/<filename>.

    Uses ARCHIVE_ACCESS_KEY and ARCHIVE_SECRET_KEY from env, or the internetarchive
    library's default config (~/.config/ia.ini from `ia configure`).
    """
    local_path = Path(local_path)
    if not local_path.exists():
        raise FileNotFoundError(local_path)
    item_id = get_item_id()
    # Use the last path part as the remote filename (e.g. 2025-02-25.mp3)
    remote_name = Path(object_key).name
    size_mb = local_path.stat().st_size / (1024 * 1024)
    logger.info("Uploading to Archive.org item=%s file=%s (%.2f MB)", item_id, remote_name, size_mb)
    access_key = os.environ.get("ARCHIVE_ACCESS_KEY")
    secret_key = os.environ.get("ARCHIVE_SECRET_KEY")
    kwargs = {remote_name: str(local_path)}
    r = ia_upload(
        item_id,
        kwargs,
        access_key=access_key,
        secret_key=secret_key,
    )
    if r and len(r) > 0:
        code = getattr(r[0], "status_code", None)
        if code is not None and code not in (200, 201):
            logger.error("Archive.org upload failed: status_code=%s response=%s", code, r)
            raise RuntimeError(f"Archive.org upload failed: {r}")
    url = f"{BASE_URL}/{item_id}/{remote_name}"
    logger.info("Archive.org upload succeeded: %s", url)
    return url
