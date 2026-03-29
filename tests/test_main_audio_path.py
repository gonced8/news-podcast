from pathlib import Path

from news_podcast.main import _episode_audio_path


def test_episode_audio_path_preserves_title_in_filename() -> None:
    episodes_dir = Path("episodes")

    path = _episode_audio_path(
        episodes_dir,
        "2026-03-28 Mísseis carros elétricos e o novo tabuleiro",
    )

    assert path == Path(
        "episodes/2026-03-28_Mísseis_carros_elétricos_e_o_novo_tabuleiro.m4a"
    )


def test_episode_audio_path_falls_back_to_date_only_when_no_tail() -> None:
    episodes_dir = Path("episodes")

    path = _episode_audio_path(episodes_dir, "2026-03-28")

    assert path == Path("episodes/2026-03-28.m4a")
