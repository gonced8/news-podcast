import json
from datetime import date
from pathlib import Path

from news_podcast.cli import _load_episode_meta, _title_from_audio_filename


def test_title_from_audio_filename_uses_tail_and_replaces_underscores() -> None:
    episode_date = date(2026, 3, 28)
    file_path = Path("episodes/2026-03-28_Mísseis_carros_elétricos_e_o_novo_tabuleiro.m4a")

    title = _title_from_audio_filename(episode_date, file_path)

    assert title == "2026-03-28 Mísseis carros elétricos e o novo tabuleiro"


def test_title_from_audio_filename_returns_none_when_only_date() -> None:
    episode_date = date(2026, 3, 28)
    file_path = Path("episodes/2026-03-28.m4a")

    title = _title_from_audio_filename(episode_date, file_path)

    assert title is None


def test_load_episode_meta_reads_feed_title(tmp_path: Path) -> None:
    episode_date = date(2026, 3, 29)
    meta = {"feed_title": "2026-03-29 Do Mar Vermelho às rendas", "audio_file": "2026-03-29_slug.m4a"}
    (tmp_path / "2026-03-29.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False),
        encoding="utf-8",
    )
    loaded = _load_episode_meta(tmp_path, episode_date)
    assert loaded == meta


def test_load_episode_meta_returns_none_when_missing(tmp_path: Path) -> None:
    loaded = _load_episode_meta(tmp_path, date(2026, 1, 1))
    assert loaded is None
