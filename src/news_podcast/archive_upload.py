"""Upload episode MP3 to Archive.org and return public URL.

Archive.org offers free, unlimited storage and bandwidth. Get IA-S3 credentials
at https://archive.org/account/s3.php and set ARCHIVE_ACCESS_KEY and ARCHIVE_SECRET_KEY
(or use ia configure for local ~/.config/ia.ini).
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from internetarchive import upload as ia_upload

logger = logging.getLogger(__name__)

# Default item identifier for the podcast (one item = one show, many episode files)
DEFAULT_ITEM_ID = "news-podcast-goncaloraposo"
BASE_URL = "https://archive.org/download"


def get_item_id() -> str:
    """Return the Archive.org item identifier from env or default."""
    return os.environ.get("ARCHIVE_ITEM_ID", DEFAULT_ITEM_ID).strip() or DEFAULT_ITEM_ID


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
