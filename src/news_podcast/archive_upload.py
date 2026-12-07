"""Upload episode MP3 to Archive.org and return public URL.

Archive.org offers free, unlimited storage and bandwidth. Get IA-S3 credentials
at https://archive.org/account/s3.php and set ARCHIVE_ACCESS_KEY and ARCHIVE_SECRET_KEY
(or use ia configure for local ~/.config/ia.ini).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import requests
from internetarchive import upload as ia_upload

logger = logging.getLogger(__name__)

# Default item identifier for the podcast (one item = one show, many episode files)
DEFAULT_ITEM_ID = "news-podcast-gonced8"
BASE_URL = "https://archive.org/download"
METADATA_URL = "https://archive.org/metadata"
IA_UPLOAD_RETRY_DELAYS = (60, 120, 240, 480, 900)
# Archive.org briefly answers 403 for a file that was just replaced (its task is still running).
IA_DOWNLOAD_RETRY_STATUSES = {403, 429, 500, 502, 503, 504}
IA_DOWNLOAD_RETRY_DELAYS = (15, 30, 60, 120, 240)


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


def _get_artifact(url: str) -> requests.Response:
    """GET a public item file, retrying the transient errors Archive.org returns after writes."""
    for delay in (*IA_DOWNLOAD_RETRY_DELAYS, None):
        response = requests.get(url, timeout=120)
        if response.status_code not in IA_DOWNLOAD_RETRY_STATUSES or delay is None:
            return response
        logger.warning(
            "GET %s returned %d; retrying in %ds", url, response.status_code, delay
        )
        time.sleep(delay)
    raise AssertionError("unreachable")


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

    r_feed = _get_artifact(feed_url)
    if r_feed.status_code == 404:
        raise RuntimeError(
            "No feed.xml on Internet Archive yet. Create minimal docs/feed.xml and "
            "docs/_data/episodes.json (episodes list can be []), then run:\n"
            "  news-podcast publish"
        )
    r_feed.raise_for_status()
    feed_dest.write_text(r_feed.text, encoding="utf-8")
    logger.info("Downloaded %s -> %s", feed_url, feed_dest)

    r_json = _get_artifact(json_url)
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
        raise TypeError("episodes.json from Archive must be a JSON array")
    json_dest.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    logger.info("Downloaded %s -> %s", json_url, json_dest)


def _is_retryable_upload_error(exc: BaseException) -> bool:
    """Return whether an Archive upload failure is likely to be transient."""
    response = getattr(exc, "response", None)
    status_code = getattr(response, "status_code", None)
    if status_code in {429, 502, 503, 504}:
        return True
    message = str(exc).lower()
    return any(
        marker in message
        for marker in (
            "429",
            "502",
            "503",
            "504",
            "slow down",
            "total_tasks_queued",
        )
    )


def _upload_named_file(
    local_path: Path,
    remote_name: str,
    *,
    queue_derive: bool | None = None,
    retry_delays: tuple[int, ...] = IA_UPLOAD_RETRY_DELAYS,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    """Upload one file, retrying only transient Archive.org failures."""
    item_id = get_item_id()
    access_key = os.environ.get("ARCHIVE_ACCESS_KEY")
    secret_key = os.environ.get("ARCHIVE_SECRET_KEY")

    for attempt in range(1, len(retry_delays) + 2):
        try:
            responses = ia_upload(
                item_id,
                {remote_name: str(local_path)},
                access_key=access_key,
                secret_key=secret_key,
                queue_derive=queue_derive,
                verify=True,
                retries=0,
            )
            for response in responses or []:
                code = getattr(response, "status_code", None)
                if code is not None and code not in (200, 201):
                    raise RuntimeError(
                        f"Archive.org upload failed: status_code={code} response={response}"
                    )
            return
        except Exception as exc:
            if attempt > len(retry_delays) or not _is_retryable_upload_error(exc):
                raise
            delay = retry_delays[attempt - 1]
            logger.warning(
                "Transient Archive.org upload failure for %s (attempt %d/%d): %s; "
                "retrying in %ds",
                remote_name,
                attempt,
                len(retry_delays) + 1,
                exc,
                delay,
            )
            sleep_fn(delay)


def upload_feed_file(local_path: Path, remote_name: str) -> None:
    """Upload one public feed artifact to the configured Archive.org item."""
    local_path = Path(local_path)
    if remote_name not in {"feed.xml", "episodes.json"}:
        raise ValueError(f"Unsupported feed artifact: {remote_name}")
    if not local_path.is_file():
        raise FileNotFoundError(local_path)
    item_id = get_item_id()
    logger.info("Uploading %s to Archive.org item=%s", remote_name, item_id)
    # These files are consumed directly and do not need IA derivatives. Avoiding
    # a derive task also avoids unnecessary pressure on IA's global task queue.
    _upload_named_file(local_path, remote_name, queue_derive=False)
    logger.info("Published %s to %s/%s/%s", remote_name, BASE_URL, item_id, remote_name)


def upload_feed_files(
    feed_path: Path,
    episodes_path: Path,
    *,
    target: str = "all",
) -> None:
    """Upload one or both public feed artifacts to Archive.org."""
    feed_path = Path(feed_path)
    episodes_path = Path(episodes_path)
    if target not in {"episodes", "feed", "all"}:
        raise ValueError(f"Unsupported publish target: {target}")
    # Publish the website index first. If the feed upload then fails, the website
    # can already expose the episode and the feed-only job can be retried safely.
    if target in {"episodes", "all"}:
        upload_feed_file(episodes_path, "episodes.json")
    if target in {"feed", "all"}:
        upload_feed_file(feed_path, "feed.xml")


def reconcile_feed_artifacts(
    feed_path: Path,
    episodes_path: Path,
    *,
    prefer_local_date: str | None = None,
) -> None:
    """Merge public episodes into a local checkpoint and rebuild its RSS feed.

    Public entries win date conflicts except for ``prefer_local_date``, which
    identifies the episode this run is publishing. This makes rerunning an old
    checkpoint monotonic without discarding an intended update to its episode.
    """
    from news_podcast.feed import build_feed_xml, load_episodes_json, save_episodes_json

    feed_path = Path(feed_path)
    episodes_path = Path(episodes_path)
    with tempfile.TemporaryDirectory(prefix="news-podcast-public-") as temp_dir:
        remote_docs = Path(temp_dir) / "docs"
        download_feed_artifacts(remote_docs)
        public_episodes = load_episodes_json(remote_docs / "_data" / "episodes.json")

    local_episodes = load_episodes_json(episodes_path)

    def episode_identity(episode: dict) -> tuple[str, str]:
        episode_date = episode.get("date")
        if isinstance(episode_date, str) and episode_date:
            return ("date", episode_date)
        for field in ("url", "guid"):
            value = episode.get(field)
            if isinstance(value, str) and value:
                return (field, value)
        return ("content", json.dumps(episode, sort_keys=True, ensure_ascii=False))

    local_preferred = any(
        episode.get("date") == prefer_local_date for episode in local_episodes
    )
    preserved_public = [
        episode
        for episode in public_episodes
        if not (local_preferred and episode.get("date") == prefer_local_date)
    ]
    public_identities = {episode_identity(episode) for episode in preserved_public}
    merged = list(preserved_public)
    for episode in local_episodes:
        identity = episode_identity(episode)
        if identity in public_identities:
            continue
        merged.append(episode)
        public_identities.add(identity)
    merged.sort(key=lambda episode: str(episode.get("date") or ""), reverse=True)

    save_episodes_json(episodes_path, merged)
    feed_path.parent.mkdir(parents=True, exist_ok=True)
    feed_path.write_text(build_feed_xml(merged), encoding="utf-8")
    logger.info(
        "Reconciled publication state: %d public + %d local = %d episodes",
        len(public_episodes),
        len(local_episodes),
        len(merged),
    )


def _file_md5(path: Path) -> str:
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _remote_file_matches(local_path: Path, remote_name: str, item_id: str) -> bool:
    """Return whether IA metadata reports the same remote file size and MD5."""
    try:
        response = requests.get(f"{METADATA_URL}/{item_id}", timeout=120)
        response.raise_for_status()
        files = response.json().get("files", [])
    except (requests.RequestException, ValueError, AttributeError) as exc:
        logger.warning("Could not inspect Archive.org metadata; upload will continue: %s", exc)
        return False

    expected_size = str(local_path.stat().st_size)
    expected_md5: str | None = None
    for remote in files:
        if remote.get("name") != remote_name or str(remote.get("size")) != expected_size:
            continue
        if expected_md5 is None:
            expected_md5 = _file_md5(local_path)
        return str(remote.get("md5") or "").lower() == expected_md5
    return False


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
    url = f"{BASE_URL}/{item_id}/{remote_name}"
    if _remote_file_matches(local_path, remote_name, item_id):
        logger.info("Archive.org already has identical file; skipping upload: %s", url)
        return url
    logger.info("Uploading to Archive.org item=%s file=%s (%.2f MB)", item_id, remote_name, size_mb)
    _upload_named_file(local_path, remote_name)
    logger.info("Archive.org upload succeeded: %s", url)
    return url
