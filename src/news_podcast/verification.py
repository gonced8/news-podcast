"""Verify that a published episode is visible on Internet Archive."""

from __future__ import annotations

import argparse
import json
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib.parse import quote
from urllib.request import Request, urlopen

VERIFICATION_ERRORS = (
    OSError,
    ValueError,
    TypeError,
    AttributeError,
    ET.ParseError,
    HTTPException,
)


def _cache_busted(url: str, token: int) -> str:
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}verify={token}"


def verify_publication(
    episodes_path: Path,
    episode_date: str,
    item_id: str,
    *,
    max_wait_seconds: float = 1800,
    retry_interval: float = 30,
    request_timeout: float = 120,
    opener: Callable[..., Any] = urlopen,
    sleep_fn: Callable[[float], None] = time.sleep,
    monotonic_fn: Callable[[], float] = time.monotonic,
    token_fn: Callable[[], int] = time.time_ns,
    log_fn: Callable[[str], None] = print,
) -> None:
    """Wait until the episode indexes and audio are all publicly consistent.

    Each resource is checked independently so failures identify the exact
    Archive.org object. Every request gets a cache-busting query parameter,
    including the new audio file, whose initial 404 may otherwise be cached.
    """
    expected = json.loads(Path(episodes_path).read_text(encoding="utf-8"))
    matches = [episode for episode in expected if episode.get("date") == episode_date]
    if len(matches) != 1:
        raise ValueError(f"Expected one local episode for {episode_date}, found {len(matches)}")

    episode = matches[0]
    expected_url = str(episode["url"])
    expected_size = int(episode["length"])
    audio_url = quote(expected_url, safe=":/?=&")
    base = f"https://archive.org/download/{item_id}"
    deadline = monotonic_fn() + max_wait_seconds
    attempt = 0
    last_failures: list[str] = []

    while True:
        attempt += 1
        token = token_fn()
        failures: list[str] = []
        public_episodes: list[dict] | None = None
        public_feed_urls: set[str | None] | None = None
        public_size: int | None = None

        episodes_url = _cache_busted(f"{base}/episodes.json", token)
        try:
            with opener(episodes_url, timeout=request_timeout) as response:
                public_episodes = json.load(response)
        except VERIFICATION_ERRORS as exc:
            failures.append(f"episodes.json ({episodes_url}): {type(exc).__name__}: {exc}")

        feed_url = _cache_busted(f"{base}/feed.xml", token)
        try:
            with opener(feed_url, timeout=request_timeout) as response:
                public_feed = ET.fromstring(response.read())
            public_feed_urls = {
                enclosure.get("url")
                for enclosure in public_feed.iter("enclosure")
                if enclosure.get("url")
            }
        except VERIFICATION_ERRORS as exc:
            failures.append(f"feed.xml ({feed_url}): {type(exc).__name__}: {exc}")

        checked_audio_url = _cache_busted(audio_url, token)
        try:
            request = Request(checked_audio_url, method="HEAD")
            with opener(request, timeout=request_timeout) as response:
                public_size = int(response.headers.get("Content-Length") or 0)
        except VERIFICATION_ERRORS as exc:
            failures.append(f"audio ({checked_audio_url}): {type(exc).__name__}: {exc}")

        if public_episodes is not None:
            public_matches = [
                entry for entry in public_episodes if entry.get("date") == episode_date
            ]
            if len(public_matches) != 1:
                failures.append(
                    f"episodes.json: expected one episode for {episode_date}, "
                    f"found {len(public_matches)}"
                )
            elif public_matches[0].get("url") != expected_url:
                failures.append("episodes.json: published episode URL does not match")
        if public_feed_urls is not None and expected_url not in public_feed_urls:
            failures.append("feed.xml: expected enclosure URL is missing")
        if public_size is not None and public_size != expected_size:
            failures.append(
                f"audio: expected {expected_size} bytes, found {public_size} bytes"
            )

        if not failures:
            log_fn(f"Verified public episode {episode_date} on attempt {attempt}")
            return

        last_failures = failures
        log_fn(
            f"Verification attempt {attempt} failed:\n"
            + "\n".join(f"- {failure}" for failure in failures)
        )
        remaining = deadline - monotonic_fn()
        if remaining <= 0:
            details = "; ".join(last_failures)
            raise RuntimeError(
                f"Public Archive.org files did not converge within "
                f"{max_wait_seconds:g} seconds. Last failures: {details}"
            )
        sleep_fn(min(retry_interval, remaining))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episodes", type=Path, required=True)
    parser.add_argument("--date", required=True, dest="episode_date")
    parser.add_argument("--item-id", default="news-podcast-gonced8")
    parser.add_argument("--max-wait-seconds", type=float, default=1800)
    parser.add_argument("--retry-interval", type=float, default=30)
    args = parser.parse_args()
    verify_publication(
        args.episodes,
        args.episode_date,
        args.item_id,
        max_wait_seconds=args.max_wait_seconds,
        retry_interval=args.retry_interval,
    )


if __name__ == "__main__":
    main()
