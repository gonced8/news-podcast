from types import SimpleNamespace

from news_podcast import audio


def test_duration_is_read_from_audio_metadata(tmp_path, monkeypatch):
    path = tmp_path / "episode.m4a"
    path.write_bytes(b"audio")
    monkeypatch.setattr(
        audio.mutagen, "File", lambda p: SimpleNamespace(info=SimpleNamespace(length=1155.29))
    )
    assert audio.get_audio_duration_seconds(path) == 1155


def test_unreadable_or_missing_audio_has_no_duration(tmp_path, monkeypatch):
    assert audio.get_audio_duration_seconds(tmp_path / "missing.m4a") is None
    path = tmp_path / "notes.txt"
    path.write_text("not audio")
    monkeypatch.setattr(audio.mutagen, "File", lambda p: None)
    assert audio.get_audio_duration_seconds(path) is None
