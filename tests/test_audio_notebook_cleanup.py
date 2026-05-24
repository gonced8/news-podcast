import asyncio
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from news_podcast.audio import _delete_oldest_notebook_if_needed


class FakeNotebooks:
    def __init__(self, notebooks: list[SimpleNamespace]) -> None:
        self._notebooks = notebooks
        self.deleted_ids: list[str] = []

    async def list(self) -> list[SimpleNamespace]:
        return self._notebooks

    async def delete(self, notebook_id: str) -> None:
        self.deleted_ids.append(notebook_id)


class FakeClient:
    def __init__(self, notebooks: list[SimpleNamespace]) -> None:
        self.notebooks = FakeNotebooks(notebooks)


def _notebook(notebook_id: str, created_at: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=notebook_id,
        title=f"Notebook {notebook_id}",
        created_at=datetime.fromisoformat(created_at).replace(tzinfo=timezone.utc),
    )


class NotebookCleanupTests(unittest.TestCase):
    def test_delete_oldest_notebook_when_count_reaches_threshold(self) -> None:
        client = FakeClient(
            [
                _notebook("newer", "2026-01-02T00:00:00"),
                _notebook("oldest", "2026-01-01T00:00:00"),
                _notebook("newest", "2026-01-03T00:00:00"),
            ]
        )

        asyncio.run(_delete_oldest_notebook_if_needed(client, threshold=3))

        self.assertEqual(client.notebooks.deleted_ids, ["oldest"])


    def test_skip_notebook_cleanup_when_count_is_below_threshold(self) -> None:
        client = FakeClient(
            [
                _notebook("oldest", "2026-01-01T00:00:00"),
                _notebook("newer", "2026-01-02T00:00:00"),
            ]
        )

        asyncio.run(_delete_oldest_notebook_if_needed(client, threshold=3))

        self.assertEqual(client.notebooks.deleted_ids, [])
