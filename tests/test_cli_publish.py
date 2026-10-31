from pathlib import Path

from news_podcast import archive_upload
from news_podcast.cli import cmd_publish


def test_cmd_publish_passes_selected_target(monkeypatch, tmp_path: Path) -> None:
    feed = tmp_path / "feed.xml"
    episodes = tmp_path / "episodes.json"
    seen = []
    monkeypatch.setattr(
        archive_upload,
        "reconcile_feed_artifacts",
        lambda feed_path, episodes_path, *, prefer_local_date: seen.append(
            (feed_path, episodes_path, prefer_local_date)
        ),
    )
    monkeypatch.setattr(
        archive_upload,
        "upload_feed_files",
        lambda feed_path, episodes_path, *, target: seen.append((feed_path, episodes_path, target)),
    )

    cmd_publish(feed, episodes, target="episodes")

    assert seen == [
        (feed, episodes, None),
        (feed, episodes, "episodes"),
    ]
