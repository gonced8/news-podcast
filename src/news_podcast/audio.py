"""Generate podcast audio from a news document using notebooklm-py."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
from pathlib import Path

from notebooklm import (
    AudioFormat,
    AudioLength,
    NotebookLMClient,
)

logger = logging.getLogger(__name__)

# Env key for optional episode duration override (e.g. "short" for ~5 min, "medium" for ~10 min).
# Note: "long" is not available for pt-PT; default is medium.
EPISODE_DURATION_ENV = "EPISODE_DURATION"
NOTEBOOK_CLEANUP_THRESHOLD = 50

_AUDIO_LENGTH_MAP = {
    "short": AudioLength.SHORT,
    "5": AudioLength.SHORT,
    "default": AudioLength.DEFAULT,
    "medium": AudioLength.DEFAULT,
    "long": AudioLength.LONG,
    "20": AudioLength.LONG,
}


def get_audio_length_from_env() -> AudioLength:
    """Return AudioLength from EPISODE_DURATION env var, or DEFAULT (medium) if unset/invalid."""
    raw = (os.environ.get(EPISODE_DURATION_ENV) or "").strip().lower()
    if not raw:
        return AudioLength.DEFAULT
    return _AUDIO_LENGTH_MAP.get(raw, AudioLength.DEFAULT)


async def _wait_for_audio_with_feedback(
    client: NotebookLMClient,
    notebook_id: str,
    task_id: str,
    timeout: float = 3600.0,
    initial_interval: float = 5.0,
    max_interval: float = 60.0,
) -> None:
    """Poll until audio generation is complete, printing status each time."""
    start = asyncio.get_running_loop().time()
    interval = initial_interval
    last_status = None
    while True:
        status = await client.artifacts.poll_status(notebook_id, task_id)
        if status.status != last_status:
            last_status = status.status
            logger.info("NotebookLM generation status: %s", status.status)
        if status.is_complete:
            return
        if status.is_failed:
            err = getattr(status, "error", None) or "unknown"
            raise RuntimeError(f"NotebookLM audio generation failed: {err}")
        elapsed = asyncio.get_running_loop().time() - start
        if elapsed > timeout:
            raise TimeoutError(f"Audio generation timed out after {timeout:.0f}s")
        sleep_for = min(interval, timeout - elapsed)
        if sleep_for > 0:
            await asyncio.sleep(sleep_for)
        interval = min(interval * 1.5, max_interval)


async def _delete_oldest_notebook_if_needed(
    client: NotebookLMClient,
    *,
    threshold: int = NOTEBOOK_CLEANUP_THRESHOLD,
) -> None:
    """Delete the oldest NotebookLM notebook when the account is at or above threshold."""
    notebooks = await client.notebooks.list()
    if len(notebooks) < threshold:
        logger.info(
            "NotebookLM cleanup skipped: %d notebooks (threshold: %d)",
            len(notebooks),
            threshold,
        )
        return

    notebooks_with_timestamps = [
        notebook
        for notebook in notebooks
        if getattr(notebook, "created_at", None) is not None
        or getattr(notebook, "updated_at", None) is not None
    ]
    if not notebooks_with_timestamps:
        logger.warning(
            "NotebookLM cleanup skipped: %d notebooks but none had a timestamp",
            len(notebooks),
        )
        return

    oldest = min(
        notebooks_with_timestamps,
        key=lambda notebook: getattr(notebook, "created_at", None) or notebook.updated_at,
    )
    notebook_id = oldest.id
    logger.info(
        "NotebookLM cleanup: deleting oldest notebook %s (%s)",
        notebook_id,
        getattr(oldest, "title", "untitled"),
    )
    await client.notebooks.delete(notebook_id)


async def generate_episode_async(
    news_document: str,
    output_path: str | Path,
    *,
    title: str = "Notícias do dia",
    language: str = "pt_PT",
    audio_format: AudioFormat = AudioFormat.DEEP_DIVE,
    audio_length: AudioLength | None = None,
    instructions: str | None = (
        "Dois apresentadores portugueses a discutir as notícias do dia anterior "
        "em tom conversacional. Todo o episódio deve ser em português europeu "
        "(português de Portugal), com pronúncia, vocabulário e construções "
        "gramaticais de Portugal. Não usar português do Brasil nem sotaque brasileiro."
    ),
) -> tuple[Path, str]:
    """
    Create a notebook, add the news document as a text source, generate audio, and download.

    Returns (output_path, episode_title). The title is taken from the NotebookLM audio artifact
    (as shown in the UI); if missing, falls back to the notebook title we passed.

    Uses NOTEBOOKLM_AUTH_JSON if set (CI); otherwise uses default storage (e.g. from notebooklm login).
    Episode length can be overridden with EPISODE_DURATION (e.g. "short" for ~5 min, "medium" for ~10 min).
    """
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if audio_length is None:
        audio_length = get_audio_length_from_env()
    if language.lower().replace("-", "_") == "pt_pt" and audio_length == AudioLength.LONG:
        logger.warning(
            "Long audio is unavailable for %s; using the default episode duration", language
        )
        audio_length = AudioLength.DEFAULT
    logger.info("Episode duration: %s (set EPISODE_DURATION to override)", audio_length.name)

    artifact_title = title  # fallback if we cannot read from API
    client = await NotebookLMClient.from_storage()
    async with client:
        await _delete_oldest_notebook_if_needed(client)
        logger.info("Creating NotebookLM notebook: %s", title)
        nb = await client.notebooks.create(title)
        logger.info("Adding news document as source (waiting for processing)")
        await client.sources.add_text(
            nb.id,
            title=title,
            content=news_document,
            wait=True,
            wait_timeout=300.0,
        )
        logger.info(
            "Starting audio generation (language=%s, format=%s, length=%s)",
            language,
            audio_format,
            audio_length,
        )
        status = await client.artifacts.generate_audio(
            nb.id,
            language=language,
            instructions=instructions,
            audio_format=audio_format,
            audio_length=audio_length,
        )
        logger.info(
            "Waiting for audio generation (task_id=%s, timeout=3600s)",
            status.task_id[:16] + "...",
        )
        await _wait_for_audio_with_feedback(
            client,
            nb.id,
            status.task_id,
            timeout=3600.0,
        )
        logger.info("Downloading audio to %s", path)
        await client.artifacts.download_audio(nb.id, str(path))
        # Use the title NotebookLM assigned to the audio artifact (shown in UI)
        audio_artifacts = await client.artifacts.list_audio(nb.id)
        artifact_title = (
            audio_artifacts[0].title.strip()
            if audio_artifacts and audio_artifacts[0].title
            else title
        )
    logger.info("Audio generation finished successfully")
    return (path, artifact_title)


def generate_episode(
    news_document: str,
    output_path: str | Path,
    **kwargs: object,
) -> tuple[Path, str]:
    """Synchronous wrapper for generate_episode_async. Returns (path, episode_title)."""
    return asyncio.run(generate_episode_async(news_document, output_path, **kwargs))


def get_audio_duration_seconds(path: Path) -> int | None:
    """
    Return the duration of an audio file in seconds using ffprobe.

    Requires ffprobe to be available in PATH.
    """
    if not path.exists():
        return None

    if not shutil.which("ffprobe"):
        logger.warning("ffprobe not found in PATH; cannot extract duration for %s", path)
        return None

    try:
        proc = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=nokey=1:noprint_wrappers=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        value = (proc.stdout or "").strip()
        if value:
            seconds = round(float(value))
            if seconds > 0:
                return seconds
    except (OSError, subprocess.SubprocessError, ValueError, OverflowError):
        return None

    return None


def get_client_auth_path() -> str | None:
    """Return storage path from NOTEBOOKLM_AUTH_JSON or NOTEBOOKLM_HOME if set."""
    if os.environ.get("NOTEBOOKLM_AUTH_JSON"):
        return None
    return os.environ.get("NOTEBOOKLM_HOME", os.path.expanduser("~/.notebooklm"))
