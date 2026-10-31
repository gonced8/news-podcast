import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from news_podcast.feed import save_episodes_json, update_episode_url


class UpdateEpisodeUrlTests(unittest.TestCase):
    def _write_placeholder(self, docs_dir: Path, *, title: str, description: str = "") -> None:
        (docs_dir / "_data").mkdir(parents=True, exist_ok=True)
        episodes = [
            {
                "date": "2026-03-27",
                "title": title,
                "description": description,
                "url": "",
                "pub_date": datetime.now(timezone.utc).isoformat(),
            }
        ]
        save_episodes_json(docs_dir / "_data" / "episodes.json", episodes)

    def _write_published(self, docs_dir: Path) -> None:
        self._write_placeholder(docs_dir, title="Título existente")
        path = docs_dir / "_data" / "episodes.json"
        episodes = json.loads(path.read_text())
        episodes[0]["url"] = "https://example.com/old.m4a"
        save_episodes_json(path, episodes)

    def _update(self, docs_dir: Path) -> dict:
        ok = update_episode_url(
            docs_dir=docs_dir,
            episode_date=date.fromisoformat("2026-03-27"),
            url="https://example.com/episodes/2026-03-27.m4a",
            length=123,
            duration_seconds=60,
            title="2026-03-27 Example title",
            description="Resumo das principais notícias do dia 2026-03-27 (edição Portugal).",
            articles=[{"title": "A", "url": "https://a", "category": "Notícias"}],
        )
        self.assertTrue(ok)
        return json.loads((docs_dir / "_data" / "episodes.json").read_text())[0]

    def test_backfills_blank_placeholder_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            docs_dir = Path(td)
            self._write_placeholder(docs_dir, title="", description="")
            out = self._update(docs_dir)
            self.assertEqual(out["title"], "2026-03-27 Example title")
            self.assertTrue(out["description"].startswith("Resumo das principais notícias"))
            self.assertEqual(out["articles"][0]["title"], "A")

    def test_backfills_date_only_placeholder_title(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            docs_dir = Path(td)
            self._write_placeholder(docs_dir, title="2026-03-27")
            out = self._update(docs_dir)
            self.assertEqual(out["title"], "2026-03-27 Example title")

    def test_preserves_custom_existing_title(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            docs_dir = Path(td)
            self._write_placeholder(docs_dir, title="Título manual")
            out = self._update(docs_dir)
            self.assertEqual(out["title"], "Título manual")

    def test_updates_existing_published_episode_without_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            docs_dir = Path(td)
            self._write_published(docs_dir)
            out = self._update(docs_dir)
            episodes = json.loads((docs_dir / "_data" / "episodes.json").read_text())
            self.assertEqual(len(episodes), 1)
            self.assertEqual(out["url"], "https://example.com/episodes/2026-03-27.m4a")


if __name__ == "__main__":
    unittest.main()
