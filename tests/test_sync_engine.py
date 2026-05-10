import os
import shutil
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from notion_mirror.models import (
    LinkContext,
    MirrorCounts,
    MirrorPaths,
    MirrorSnapshot,
    RunOptions,
    SectionSpec,
)
from notion_mirror.state_store import StateStore
from notion_mirror.sync_engine import SyncEngine


def dummy_renderer(_page, _context):
    raise AssertionError("renderer should not be called in sync tests")


class FakeNotionClient:
    def __init__(
        self,
        *,
        changed_pages=None,
        trashed_pages=None,
        fetched_pages=None,
        query_sequences=None,
        trashed_query_sequences=None,
    ) -> None:
        self.changed_pages = changed_pages or {}
        self.trashed_pages = trashed_pages or {}
        self.fetched_pages = fetched_pages or {}
        self.query_sequences = {
            data_source_id: [list(batch) for batch in batches]
            for data_source_id, batches in (query_sequences or {}).items()
        }
        self.trashed_query_sequences = {
            data_source_id: [list(batch) for batch in batches]
            for data_source_id, batches in (trashed_query_sequences or {}).items()
        }
        self.query_counts: dict[str, int] = {}

    def _next_pages(self, data_source_id, *, in_trash: bool = False):
        sequence_map = self.trashed_query_sequences if in_trash else self.query_sequences
        fallback_map = self.trashed_pages if in_trash else self.changed_pages
        counter_suffix = ":trash" if in_trash else ":live"
        counter_key = f"{data_source_id}{counter_suffix}"
        sequence = sequence_map.get(data_source_id)
        if not sequence:
            return list(fallback_map.get(data_source_id, []))
        current = self.query_counts.get(counter_key, 0)
        self.query_counts[counter_key] = current + 1
        if current < len(sequence):
            return list(sequence[current])
        return list(sequence[-1])

    def query_data_source(self, data_source_id, **_kwargs):
        return self._next_pages(data_source_id, in_trash=bool(_kwargs.get("in_trash")))

    def query_data_source_filtered(self, data_source_id, **_kwargs):
        return self._next_pages(data_source_id, in_trash=bool(_kwargs.get("in_trash")))

    def get_page(self, page_id):
        return self.fetched_pages[page_id]


def make_paths(tmpdir: str) -> MirrorPaths:
    vault = Path(tmpdir)
    return MirrorPaths(
        vault=vault,
        mirror=vault / "mirror",
        diary_dir=vault / "mirror" / "diary",
        log_file=vault / "mirror" / "log.md",
        state_file=vault / "mirror" / ".state.json",
    )


class SyncEngineTests(unittest.TestCase):
    def make_tempdir(self, name: str) -> Path:
        tmp_root = ROOT / "tmp_tests"
        target = tmp_root / name
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir(parents=True, exist_ok=True)
        return target

    def test_sync_mirror_state_keeps_state_and_prune_consistent(self) -> None:
        tmpdir = self.make_tempdir("sync_state")
        paths = make_paths(str(tmpdir))
        (paths.mirror / "diary").mkdir(parents=True, exist_ok=True)
        stale_file = paths.mirror / "diary" / "old-note.md"
        stale_file.write_text("placeholder", encoding="utf-8")

        spec = SectionSpec(
            key="diary",
            label="Diary",
            data_source_id="diary-data-source",
            output_dir="diary",
            renderer=dummy_renderer,
            sort_by_date=True,
            group="diary",
        )
        store = StateStore(paths, ["diary"])
        engine = SyncEngine(FakeNotionClient(), store, {"diary": spec})

        previous_state = store.empty_state()
        previous_state["managed"]["diary"] = store.make_state_section(
            pages={},
            known_paths=["diary/old-note.md"],
            last_successful_sync_at="2026-04-24T00:00:00Z",
        )

        snapshot = MirrorSnapshot(
            diary_pages=[],
            para_pages={},
            link_context=LinkContext(local_by_page_id={}, notes_by_slug={}, future_by_page_id={}),
            managed_pages={"diary": {}},
            retired_page_ids={"diary": []},
        )
        options = RunOptions(
            overwrite=True,
            incremental=True,
            mode="Incremental Sync",
            limit=None,
            prune=True,
            sync_started_at="2026-04-26T00:00:00Z",
            window_days=3,
        )
        zero_counts: MirrorCounts = {"written": 0, "skipped": 0, "errors": 0}

        deleted_paths = engine.sync_mirror_state(
            snapshot,
            previous_state,
            options,
            zero_counts,
            zero_counts.copy(),
        )

        self.assertEqual(deleted_paths, ["diary/old-note.md"])
        self.assertFalse(stale_file.exists())

        final_state = store.load_state()
        self.assertEqual(final_state["managed"]["diary"]["pages"], {})
        self.assertEqual(final_state["managed"]["diary"]["known_paths"], [])

    def test_changed_page_referrers_are_rerender_targets(self) -> None:
        tmpdir = self.make_tempdir("referrers")
        paths = make_paths(str(tmpdir))
        specs = {
            "diary": SectionSpec(
                key="diary",
                label="Diary",
                data_source_id="diary-data-source",
                output_dir="diary",
                renderer=dummy_renderer,
                sort_by_date=True,
                group="diary",
            ),
            "projects": SectionSpec(
                key="projects",
                label="Projects",
                data_source_id="projects-data-source",
                output_dir="projects",
                renderer=dummy_renderer,
            ),
            "notes": SectionSpec(
                key="notes",
                label="Notes",
                data_source_id="notes-data-source",
                output_dir="notes",
                renderer=dummy_renderer,
            ),
        }
        store = StateStore(paths, list(specs.keys()))
        project_id = "11111111111111111111111111111111"
        note_id = "22222222222222222222222222222222"
        changed_note_page = {
            "id": note_id,
            "last_edited_time": "2026-04-26T00:00:00Z",
            "url": "https://www.notion.so/note",
            "properties": {
                "Title": {"title": [{"plain_text": "Changed note", "annotations": {}}]},
            },
        }
        project_page = {
            "id": project_id,
            "last_edited_time": "2026-04-25T00:00:00Z",
            "url": "https://www.notion.so/project",
            "properties": {
                "Name": {"title": [{"plain_text": "Referring project", "annotations": {}}]},
            },
        }
        engine = SyncEngine(
            FakeNotionClient(
                changed_pages={"notes-data-source": [changed_note_page]},
                fetched_pages={project_id: project_page},
            ),
            store,
            specs,
        )

        state = store.empty_state()
        state["managed"]["projects"] = store.make_state_section(
            pages={
                project_id: {
                    "page_id": project_id,
                    "section": "projects",
                    "path": "projects/project.md",
                    "title": "Referring project",
                    "last_edited_time": "2026-04-25T00:00:00Z",
                    "notion_url": "https://www.notion.so/project",
                    "outgoing_refs": [note_id],
                }
            },
            known_paths=["projects/project.md"],
            last_successful_sync_at="2026-04-25T00:00:00Z",
        )
        state["managed"]["notes"] = store.make_state_section(
            pages={
                note_id: {
                    "page_id": note_id,
                    "section": "notes",
                    "path": "notes/note.md",
                    "title": "Changed note",
                    "last_edited_time": "2026-04-24T00:00:00Z",
                    "notion_url": "https://www.notion.so/note",
                    "outgoing_refs": [],
                }
            },
            known_paths=["notes/note.md"],
            last_successful_sync_at="2026-04-25T00:00:00Z",
        )

        snapshot = engine.query_snapshot(
            RunOptions(
                overwrite=True,
                incremental=True,
                mode="Incremental Sync",
                limit=None,
                prune=True,
                sync_started_at="2026-04-26T12:00:00Z",
                window_days=3,
            ),
            state,
        )

        project_ids = [page["id"] for page in snapshot.para_pages["projects"]]
        self.assertIn(project_id, project_ids)

    def test_get_section_cursor_uses_latest_local_managed_file_time(self) -> None:
        tmpdir = self.make_tempdir("local_cursor")
        paths = make_paths(str(tmpdir))
        note_dir = paths.mirror / "notes"
        note_dir.mkdir(parents=True, exist_ok=True)
        note_path = note_dir / "note.md"
        note_path.write_text(
            "---\nnotion_page_id: \"11111111-1111-1111-1111-111111111111\"\n---\n",
            encoding="utf-8",
        )
        modified_at = datetime(2026, 4, 26, 12, 0, 0, tzinfo=timezone.utc).timestamp()
        os.utime(note_path, (modified_at, modified_at))

        spec = SectionSpec(
            key="notes",
            label="Notes",
            data_source_id="notes-data-source",
            output_dir="notes",
            renderer=dummy_renderer,
        )
        store = StateStore(paths, ["notes"])
        engine = SyncEngine(FakeNotionClient(), store, {"notes": spec})

        cursor = engine.get_section_cursor("notes", store.make_state_section())

        self.assertEqual(cursor, "2026-04-26T11:50:00Z")

    def test_get_section_cursor_falls_back_to_last_successful_sync_time(self) -> None:
        tmpdir = self.make_tempdir("state_cursor")
        paths = make_paths(str(tmpdir))
        spec = SectionSpec(
            key="notes",
            label="Notes",
            data_source_id="notes-data-source",
            output_dir="notes",
            renderer=dummy_renderer,
        )
        store = StateStore(paths, ["notes"])
        engine = SyncEngine(FakeNotionClient(), store, {"notes": spec})

        cursor = engine.get_section_cursor(
            "notes",
            store.make_state_section(last_successful_sync_at="2026-04-26T12:00:00Z"),
        )

        self.assertEqual(cursor, "2026-04-26T11:50:00Z")

    def test_incremental_query_retries_capture_recent_notion_updates(self) -> None:
        tmpdir = self.make_tempdir("incremental_settle")
        paths = make_paths(str(tmpdir))
        diary_spec = SectionSpec(
            key="diary",
            label="Diary",
            data_source_id="diary-data-source",
            output_dir="diary",
            renderer=dummy_renderer,
            sort_by_date=True,
            group="diary",
        )
        note_spec = SectionSpec(
            key="notes",
            label="Notes",
            data_source_id="notes-data-source",
            output_dir="notes",
            renderer=dummy_renderer,
        )
        page = {
            "id": "33333333333333333333333333333333",
            "last_edited_time": "2026-04-26T12:00:00Z",
            "url": "https://www.notion.so/note",
            "properties": {
                "Title": {"title": [{"plain_text": "Settled note", "annotations": {}}]},
            },
        }
        client = FakeNotionClient(
            query_sequences={
                "notes-data-source": [
                    [],
                    [page],
                    [page],
                ]
            }
        )
        store = StateStore(paths, ["diary", "notes"])
        engine = SyncEngine(client, store, {"diary": diary_spec, "notes": note_spec})

        state = store.empty_state()
        options = RunOptions(
            overwrite=True,
            incremental=True,
            mode="Incremental Sync",
            limit=None,
            prune=True,
            sync_started_at="2026-04-26T12:05:00Z",
            window_days=1,
        )

        with patch("notion_mirror.sync_engine.time.sleep", return_value=None):
            snapshot = engine.query_snapshot(options, state)

        self.assertEqual([entry["id"] for entry in snapshot.para_pages["notes"]], [page["id"]])
        self.assertGreaterEqual(client.query_counts.get("notes-data-source:live", 0), 2)

    def test_incremental_trashed_pages_are_retired_and_pruned(self) -> None:
        tmpdir = self.make_tempdir("incremental_trash")
        paths = make_paths(str(tmpdir))
        note_dir = paths.mirror / "notes"
        note_dir.mkdir(parents=True, exist_ok=True)
        note_path = note_dir / "deleted-note.md"
        note_path.write_text(
            "---\nnotion_page_id: \"44444444-4444-4444-4444-444444444444\"\n---\n",
            encoding="utf-8",
        )

        specs = {
            "diary": SectionSpec(
                key="diary",
                label="Diary",
                data_source_id="diary-data-source",
                output_dir="diary",
                renderer=dummy_renderer,
                sort_by_date=True,
                group="diary",
            ),
            "notes": SectionSpec(
                key="notes",
                label="Notes",
                data_source_id="notes-data-source",
                output_dir="notes",
                renderer=dummy_renderer,
            ),
        }
        deleted_page_id = "44444444444444444444444444444444"
        trashed_page = {
            "id": deleted_page_id,
            "in_trash": True,
            "last_edited_time": "2026-04-26T12:00:00Z",
            "url": "https://www.notion.so/deleted-note",
            "properties": {
                "Title": {"title": [{"plain_text": "Deleted note", "annotations": {}}]},
            },
        }
        client = FakeNotionClient(
            changed_pages={"notes-data-source": []},
            trashed_pages={"notes-data-source": [trashed_page]},
        )
        store = StateStore(paths, list(specs.keys()))
        engine = SyncEngine(client, store, specs)

        state = store.empty_state()
        state["managed"]["notes"] = store.make_state_section(
            pages={
                deleted_page_id: {
                    "page_id": deleted_page_id,
                    "section": "notes",
                    "path": "notes/deleted-note.md",
                    "title": "Deleted note",
                    "last_edited_time": "2026-04-25T00:00:00Z",
                    "notion_url": "https://www.notion.so/deleted-note",
                    "outgoing_refs": [],
                }
            },
            known_paths=["notes/deleted-note.md"],
            last_successful_sync_at="2026-04-25T00:00:00Z",
        )

        snapshot = engine.query_snapshot(
            RunOptions(
                overwrite=True,
                incremental=True,
                mode="Incremental Sync",
                limit=None,
                prune=True,
                sync_started_at="2026-04-26T12:05:00Z",
                window_days=1,
            ),
            state,
        )

        zero_counts: MirrorCounts = {"written": 0, "skipped": 0, "errors": 0}
        deleted_paths = engine.sync_mirror_state(
            snapshot,
            state,
            RunOptions(
                overwrite=True,
                incremental=True,
                mode="Incremental Sync",
                limit=None,
                prune=True,
                sync_started_at="2026-04-26T12:05:00Z",
                window_days=1,
            ),
            zero_counts,
            zero_counts.copy(),
        )

        self.assertEqual(snapshot.retired_page_ids["notes"], [deleted_page_id])
        self.assertEqual(deleted_paths, ["notes/deleted-note.md"])
        self.assertFalse(note_path.exists())

    def test_incremental_trash_queries_are_skipped_without_delete_option(self) -> None:
        tmpdir = self.make_tempdir("incremental_trash_opt_in")
        paths = make_paths(str(tmpdir))
        note_dir = paths.mirror / "notes"
        note_dir.mkdir(parents=True, exist_ok=True)
        note_path = note_dir / "deleted-note.md"
        note_path.write_text(
            "---\nnotion_page_id: \"55555555-5555-5555-5555-555555555555\"\n---\n",
            encoding="utf-8",
        )

        specs = {
            "diary": SectionSpec(
                key="diary",
                label="Diary",
                data_source_id="diary-data-source",
                output_dir="diary",
                renderer=dummy_renderer,
                sort_by_date=True,
                group="diary",
            ),
            "notes": SectionSpec(
                key="notes",
                label="Notes",
                data_source_id="notes-data-source",
                output_dir="notes",
                renderer=dummy_renderer,
            ),
        }
        page_id = "55555555555555555555555555555555"
        trashed_page = {
            "id": page_id,
            "in_trash": True,
            "last_edited_time": "2026-04-26T12:00:00Z",
            "url": "https://www.notion.so/deleted-note",
            "properties": {
                "Title": {"title": [{"plain_text": "Deleted note", "annotations": {}}]},
            },
        }
        client = FakeNotionClient(
            changed_pages={"notes-data-source": []},
            trashed_pages={"notes-data-source": [trashed_page]},
        )
        store = StateStore(paths, list(specs.keys()))
        engine = SyncEngine(client, store, specs)

        state = store.empty_state()
        state["managed"]["notes"] = store.make_state_section(
            pages={
                page_id: {
                    "page_id": page_id,
                    "section": "notes",
                    "path": "notes/deleted-note.md",
                    "title": "Deleted note",
                    "last_edited_time": "2026-04-25T00:00:00Z",
                    "notion_url": "https://www.notion.so/deleted-note",
                    "outgoing_refs": [],
                }
            },
            known_paths=["notes/deleted-note.md"],
            last_successful_sync_at="2026-04-25T00:00:00Z",
        )

        options = RunOptions(
            overwrite=True,
            incremental=True,
            mode="Incremental Sync",
            limit=None,
            prune=False,
            sync_started_at="2026-04-26T12:05:00Z",
            window_days=1,
        )
        snapshot = engine.query_snapshot(options, state)

        zero_counts: MirrorCounts = {"written": 0, "skipped": 0, "errors": 0}
        deleted_paths = engine.sync_mirror_state(
            snapshot,
            state,
            options,
            zero_counts,
            zero_counts.copy(),
        )

        self.assertEqual(snapshot.retired_page_ids["notes"], [])
        self.assertEqual(client.query_counts.get("notes-data-source:trash", 0), 0)
        self.assertEqual(deleted_paths, [])
        self.assertTrue(note_path.exists())


if __name__ == "__main__":
    unittest.main()
