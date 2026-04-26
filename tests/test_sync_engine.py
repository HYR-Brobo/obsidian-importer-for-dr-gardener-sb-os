import sys
import unittest
from pathlib import Path
import shutil
import os
from datetime import datetime, timezone
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from notion_mirror.models import LinkContext, MirrorCounts, MirrorPaths, MirrorSnapshot, RunOptions, SectionSpec
from notion_mirror.state_store import StateStore
from notion_mirror.sync_engine import SyncEngine


def dummy_renderer(_page, _context):
    raise AssertionError("renderer should not be called in sync tests")


class FakeNotionClient:
    def __init__(self, *, changed_pages=None, fetched_pages=None, query_sequences=None) -> None:
        self.changed_pages = changed_pages or {}
        self.fetched_pages = fetched_pages or {}
        self.query_sequences = {
            db_id: [list(batch) for batch in batches]
            for db_id, batches in (query_sequences or {}).items()
        }
        self.query_counts: dict[str, int] = {}

    def _next_pages(self, db_id):
        sequence = self.query_sequences.get(db_id)
        if not sequence:
            return list(self.changed_pages.get(db_id, []))
        current = self.query_counts.get(db_id, 0)
        self.query_counts[db_id] = current + 1
        if current < len(sequence):
            return list(sequence[current])
        return list(sequence[-1])

    def query_db(self, db_id, **_kwargs):
        return self._next_pages(db_id)

    def query_db_filtered(self, db_id, **_kwargs):
        return self._next_pages(db_id)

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
            label="일기",
            db_id="diary-db",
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
            mode="증분 갱신",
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
                label="일기",
                db_id="diary-db",
                output_dir="diary",
                renderer=dummy_renderer,
                sort_by_date=True,
                group="diary",
            ),
            "projects": SectionSpec(
                key="projects",
                label="프로젝트",
                db_id="projects-db",
                output_dir="projects",
                renderer=dummy_renderer,
            ),
            "notes": SectionSpec(
                key="notes",
                label="노트",
                db_id="notes-db",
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
                "제목": {"title": [{"plain_text": "변경된 노트", "annotations": {}}]},
            },
        }
        project_page = {
            "id": project_id,
            "last_edited_time": "2026-04-25T00:00:00Z",
            "url": "https://www.notion.so/project",
            "properties": {
                "이름": {"title": [{"plain_text": "참조 프로젝트", "annotations": {}}]},
            },
        }
        engine = SyncEngine(
            FakeNotionClient(
                changed_pages={"notes-db": [changed_note_page]},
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
                    "title": "참조 프로젝트",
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
                    "title": "변경된 노트",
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
                mode="증분 갱신",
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
            label="노트",
            db_id="notes-db",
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
            label="노트",
            db_id="notes-db",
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
            label="?쇨린",
            db_id="diary-db",
            output_dir="diary",
            renderer=dummy_renderer,
            sort_by_date=True,
            group="diary",
        )
        note_spec = SectionSpec(
            key="notes",
            label="?명듃",
            db_id="notes-db",
            output_dir="notes",
            renderer=dummy_renderer,
        )
        page = {
            "id": "33333333333333333333333333333333",
            "last_edited_time": "2026-04-26T12:00:00Z",
            "url": "https://www.notion.so/note",
            "properties": {
                "?쒕ぉ": {"title": [{"plain_text": "諛붾줈 諛섏쁺?섎뒗 ?명듃", "annotations": {}}]},
            },
        }
        client = FakeNotionClient(
            query_sequences={
                "notes-db": [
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
            mode="利앸텇 媛깆떊",
            limit=None,
            prune=True,
            sync_started_at="2026-04-26T12:05:00Z",
            window_days=1,
        )

        with patch("notion_mirror.sync_engine.time.sleep", return_value=None):
            snapshot = engine.query_snapshot(options, state)

        self.assertEqual([entry["id"] for entry in snapshot.para_pages["notes"]], [page["id"]])
        self.assertGreaterEqual(client.query_counts.get("notes-db", 0), 2)


if __name__ == "__main__":
    unittest.main()
