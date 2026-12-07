import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from news_podcast import archive_upload


def test_upload_named_file_retries_transient_failure(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / "episodes.json"
    source.write_text("[]\n", encoding="utf-8")
    calls = []
    sleeps = []

    def fake_upload(*args, **kwargs):
        calls.append((args, kwargs))
        if len(calls) == 1:
            raise requests.HTTPError("503 Slow Down: total_tasks_queued exceeds global_limit")
        return [SimpleNamespace(status_code=200)]

    monkeypatch.setattr(archive_upload, "ia_upload", fake_upload)
    archive_upload._upload_named_file(
        source,
        "episodes.json",
        retry_delays=(7,),
        sleep_fn=sleeps.append,
    )

    assert len(calls) == 2
    assert sleeps == [7]
    assert calls[-1][1]["verify"] is True
    assert calls[-1][1]["retries"] == 0


def test_upload_named_file_does_not_retry_permanent_failure(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / "feed.xml"
    source.write_text("<rss />\n", encoding="utf-8")
    calls = []

    def fake_upload(*args, **kwargs):
        calls.append((args, kwargs))
        raise requests.HTTPError("401 Unauthorized")

    monkeypatch.setattr(archive_upload, "ia_upload", fake_upload)
    with pytest.raises(requests.HTTPError, match="401"):
        archive_upload._upload_named_file(
            source,
            "feed.xml",
            retry_delays=(1, 2),
            sleep_fn=lambda _delay: pytest.fail("permanent errors must not sleep"),
        )

    assert len(calls) == 1


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("episodes", ["episodes.json"]),
        ("feed", ["feed.xml"]),
        ("all", ["episodes.json", "feed.xml"]),
    ],
)
def test_upload_feed_files_selects_target_and_order(
    monkeypatch,
    tmp_path: Path,
    target: str,
    expected: list[str],
) -> None:
    feed = tmp_path / "feed.xml"
    episodes = tmp_path / "episodes.json"
    feed.write_text("<rss />\n", encoding="utf-8")
    episodes.write_text("[]\n", encoding="utf-8")
    uploaded = []
    monkeypatch.setattr(
        archive_upload,
        "upload_feed_file",
        lambda _path, remote_name: uploaded.append(remote_name),
    )

    archive_upload.upload_feed_files(feed, episodes, target=target)

    assert uploaded == expected


def test_upload_feed_file_disables_derivation(monkeypatch, tmp_path: Path) -> None:
    episodes = tmp_path / "episodes.json"
    episodes.write_text("[]\n", encoding="utf-8")
    seen = []
    monkeypatch.setattr(
        archive_upload,
        "_upload_named_file",
        lambda *args, **kwargs: seen.append((args, kwargs)),
    )

    archive_upload.upload_feed_file(episodes, "episodes.json")

    assert seen[0][1]["queue_derive"] is False


def test_reconcile_feed_artifacts_preserves_newer_public_episodes(
    monkeypatch, tmp_path: Path
) -> None:
    docs = tmp_path / "docs"
    episodes = docs / "_data" / "episodes.json"
    feed = docs / "feed.xml"
    episodes.parent.mkdir(parents=True)
    old_checkpoint = [
        {
            "date": "2026-10-30",
            "title": "Stale copy of newer episode",
            "description": "Stale",
            "pub_date": "2026-10-30T01:00:00+00:00",
            "url": "https://example.test/stale.m4a",
            "length": 5,
        },
        {
            "date": "2026-10-29",
            "title": "Recovered episode",
            "description": "Recovered",
            "pub_date": "2026-10-30T01:00:00+00:00",
            "url": "https://example.test/recovered.m4a",
            "length": 10,
        }
    ]
    episodes.write_text(json.dumps(old_checkpoint), encoding="utf-8")
    feed.write_text("<rss />", encoding="utf-8")

    def fake_download(remote_docs: Path) -> None:
        remote_episodes = remote_docs / "_data" / "episodes.json"
        remote_episodes.parent.mkdir(parents=True)
        remote_episodes.write_text(
            json.dumps(
                [
                    {
                        "date": "2026-10-30",
                        "title": "Newer public episode",
                        "description": "Public",
                        "pub_date": "2026-10-31T01:00:00+00:00",
                        "url": "https://example.test/newer.m4a?x=1&y=2",
                        "length": 20,
                    }
                ]
            ),
            encoding="utf-8",
        )
        (remote_docs / "feed.xml").write_text("<rss />", encoding="utf-8")

    monkeypatch.setattr(archive_upload, "download_feed_artifacts", fake_download)

    archive_upload.reconcile_feed_artifacts(feed, episodes)

    merged = json.loads(episodes.read_text(encoding="utf-8"))
    assert [episode["date"] for episode in merged] == ["2026-10-30", "2026-10-29"]
    assert merged[0]["title"] == "Newer public episode"
    assert "https://example.test/newer.m4a?x=1&amp;y=2" in feed.read_text(encoding="utf-8")


def test_reconcile_feed_artifacts_prefers_current_runs_episode(
    monkeypatch, tmp_path: Path
) -> None:
    docs = tmp_path / "docs"
    episodes = docs / "_data" / "episodes.json"
    feed = docs / "feed.xml"
    episodes.parent.mkdir(parents=True)
    local = {
        "date": "2026-10-30",
        "title": "Completed episode",
        "description": "Local",
        "pub_date": "2026-10-31T01:00:00+00:00",
        "url": "https://example.test/completed.m4a",
        "length": 20,
    }
    episodes.write_text(json.dumps([local]), encoding="utf-8")

    def fake_download(remote_docs: Path) -> None:
        remote_episodes = remote_docs / "_data" / "episodes.json"
        remote_episodes.parent.mkdir(parents=True)
        remote_episodes.write_text(
            json.dumps([{**local, "title": "Placeholder", "url": ""}]),
            encoding="utf-8",
        )
        (remote_docs / "feed.xml").write_text("<rss />", encoding="utf-8")

    monkeypatch.setattr(archive_upload, "download_feed_artifacts", fake_download)

    archive_upload.reconcile_feed_artifacts(
        feed,
        episodes,
        prefer_local_date="2026-10-30",
    )

    merged = json.loads(episodes.read_text(encoding="utf-8"))
    assert merged == [local]


def test_upload_episode_skips_identical_remote_file(monkeypatch, tmp_path: Path) -> None:
    audio = tmp_path / "2026-10-30_episode.m4a"
    audio.write_bytes(b"audio")
    monkeypatch.setattr(archive_upload, "_remote_file_matches", lambda *args: True)
    monkeypatch.setattr(
        archive_upload,
        "_upload_named_file",
        lambda *args, **kwargs: pytest.fail("identical audio must not be uploaded"),
    )

    url = archive_upload.upload_episode(audio, "episodes/2026-10-30_episode.m4a")

    assert url.endswith("/2026-10-30_episode.m4a")


def test_remote_file_matches_size_and_md5(monkeypatch, tmp_path: Path) -> None:
    audio = tmp_path / "episode.m4a"
    audio.write_bytes(b"audio")

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "files": [
                    {
                        "name": "episode.m4a",
                        "size": str(audio.stat().st_size),
                        "md5": archive_upload._file_md5(audio),
                    }
                ]
            }

    monkeypatch.setattr(archive_upload.requests, "get", lambda *args, **kwargs: FakeResponse())

    assert archive_upload._remote_file_matches(audio, "episode.m4a", "podcast-item")



def test_download_feed_artifacts_retries_transient_403(tmp_path, monkeypatch):
    responses = [
        SimpleNamespace(status_code=200, text="<rss/>", raise_for_status=lambda: None),
        SimpleNamespace(status_code=403, text="", raise_for_status=lambda: None),
        SimpleNamespace(
            status_code=200, text="[]", raise_for_status=lambda: None, json=lambda: []
        ),
    ]
    sleeps = []
    monkeypatch.setattr(archive_upload.requests, "get", lambda *a, **k: responses.pop(0))
    monkeypatch.setattr(archive_upload.time, "sleep", sleeps.append)

    archive_upload.download_feed_artifacts(tmp_path)

    assert (tmp_path / "_data" / "episodes.json").read_text() == "[]\n"
    assert responses == []
    assert sleeps == [archive_upload.IA_DOWNLOAD_RETRY_DELAYS[0]]
