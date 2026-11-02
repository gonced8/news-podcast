import io
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request

import pytest

from news_podcast.verification import verify_publication


class FakeResponse(io.BytesIO):
    def __init__(self, body: bytes = b"", *, content_length: int = 0) -> None:
        super().__init__(body)
        self.headers = {"Content-Length": str(content_length)}


def _write_expected(tmp_path: Path) -> tuple[Path, dict]:
    episode = {
        "date": "2026-11-01",
        "url": "https://archive.org/download/podcast/episode.m4a",
        "length": 123,
    }
    path = tmp_path / "episodes.json"
    path.write_text(json.dumps([episode]), encoding="utf-8")
    return path, episode


def test_verify_publication_checks_cache_busted_audio_and_reports_its_404(
    tmp_path: Path,
) -> None:
    episodes_path, episode = _write_expected(tmp_path)
    requested: list[str] = []
    logs: list[str] = []

    def opener(request: str | Request, *, timeout: float) -> FakeResponse:
        del timeout
        url = request.full_url if isinstance(request, Request) else request
        requested.append(url)
        if url.endswith("episodes.json?verify=42"):
            return FakeResponse(json.dumps([episode]).encode())
        if url.endswith("feed.xml?verify=42"):
            feed = f'<rss><channel><item><enclosure url="{episode["url"]}" /></item></channel></rss>'
            return FakeResponse(feed.encode())
        raise HTTPError(url, 404, "Not Found", {}, None)

    with pytest.raises(RuntimeError, match="audio .*HTTPError: HTTP Error 404"):
        verify_publication(
            episodes_path,
            "2026-11-01",
            "podcast",
            max_wait_seconds=0,
            opener=opener,
            monotonic_fn=lambda: 0,
            token_fn=lambda: 42,
            log_fn=logs.append,
        )

    assert requested[-1] == f'{episode["url"]}?verify=42'
    assert "audio" in logs[0]
    assert "episodes.json" not in logs[0]


def test_verify_publication_accepts_consistent_public_files(tmp_path: Path) -> None:
    episodes_path, episode = _write_expected(tmp_path)

    def opener(request: str | Request, *, timeout: float) -> FakeResponse:
        del timeout
        url = request.full_url if isinstance(request, Request) else request
        if "episodes.json" in url:
            return FakeResponse(json.dumps([episode]).encode())
        if "feed.xml" in url:
            feed = f'<rss><channel><item><enclosure url="{episode["url"]}" /></item></channel></rss>'
            return FakeResponse(feed.encode())
        return FakeResponse(content_length=123)

    logs: list[str] = []
    verify_publication(
        episodes_path,
        "2026-11-01",
        "podcast",
        opener=opener,
        token_fn=lambda: 42,
        log_fn=logs.append,
    )

    assert logs == ["Verified public episode 2026-11-01 on attempt 1"]
