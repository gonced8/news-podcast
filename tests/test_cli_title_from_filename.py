from datetime import date
from pathlib import Path

from news_podcast.cli import _title_from_audio_filename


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
