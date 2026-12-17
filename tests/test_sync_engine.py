import os
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock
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


from notion_mirror.app import write_para_pages
from notion_mirror.models import RenderedPage
from notion_mirror.notion_client import NotionClient, RateLimiter
from notion_mirror.writer import make_counts


class TransportTests(unittest.TestCase):
    def test_query_only_sends_in_trash_when_true(self):
        client = NotionClient("placeholder")
        with patch.object(client, "notion_request") as request:
            request.return_value.json.return_value = {"results": []}
            for value in (False, None, True):
                with self.subTest(in_trash=value):
                    client.query_data_source_filtered("source", in_trash=value)
                    body = request.call_args.kwargs["json_body"]
                    if value:
                        self.assertIs(body["in_trash"], True)
                    else:
                        self.assertNotIn("in_trash", body)

    @patch("notion_mirror.notion_client.time")
    def test_bucket_and_shared_retry(self, clock):
        now = [0.0]
        clock.monotonic.side_effect = lambda: now[0]
        clock.sleep.side_effect = lambda delay: now.__setitem__(0, now[0] + delay)
        limiter = RateLimiter(2)
        for _ in range(4):
            limiter.acquire()
        self.assertEqual(now[0], 0.5)
        client = NotionClient("placeholder", retry_attempts=1)
        response = Mock(ok=False, status_code=429, headers={"Retry-After": "5"})
        response.raise_for_status.side_effect = ValueError
        with patch.object(client._session(), "request", return_value=response):
            with self.assertRaises(ValueError):
                client.notion_request("GET", "example")
        with ThreadPoolExecutor(1) as pool:
            pool.submit(client.rate_limiter.acquire).result()
        self.assertEqual(now[0], 5.5)

    def test_session_per_thread(self):
        client = NotionClient("placeholder")
        with ThreadPoolExecutor(1) as pool:
            session = pool.submit(client._session).result()
            self.assertIs(session, pool.submit(client._session).result())
            self.assertIsNot(session, client._session())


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
    def test_fetch_pages_by_id_skips_missing_referrer(self) -> None:
        client = FakeNotionClient()
        live = {"id": "live"}
        client.get_page_or_none = {"live": live}.get
        engine = SyncEngine(client, Mock(), {"notes": SimpleNamespace(group="para")})
        catalog = {pid: {"section": "notes"} for pid in ("gone", "live")}

        self.assertEqual(engine.fetch_pages_by_id(set(catalog), catalog), {"notes": [live]})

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
        self.assertIn(project_id, snapshot.referrer_ids)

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

    def test_success_cursor_precedes_local_and_settle_clamps(self):
        store = StateStore(make_paths(self.make_tempdir("settle")), ["notes"])
        store.get_latest_local_managed_timestamp = Mock(return_value=datetime(2026, 5, 1, tzinfo=timezone.utc))
        spec = SectionSpec("notes", "Notes", "source", "notes", dummy_renderer)
        client = Mock()
        client.query_data_source_filtered.return_value = []
        engine = SyncEngine(client, store, {"notes": spec})
        state = store.empty_state()
        section = state["managed"]["notes"]
        section["last_successful_sync_at"] = "2026-01-01T12:00:00Z"
        self.assertEqual(engine.get_section_cursor("notes", section), "2026-01-01T11:50:00Z")
        store.get_latest_local_managed_timestamp.assert_not_called()
        options = RunOptions(True, True, "", None, False, "2026-06-01T12:00:00Z", None)
        with patch("notion_mirror.sync_engine.time.sleep"):
            engine.run_incremental_settle_passes(options, state, {}, {})
        self.assertEqual(client.query_data_source_filtered.call_count, 2)
        for call in client.query_data_source_filtered.call_args_list:
            self.assertEqual(call.kwargs["filter_obj"]["and"][0]["last_edited_time"]["on_or_after"],
                             "2026-06-01T11:50:00Z")

    def test_parallel_referrers_stay_sorted(self):
        barrier = threading.Barrier(2, timeout=3)
        def fetch(pid):
            barrier.wait()
            return {"id": pid}
        spec = SectionSpec("notes", "Notes", "source", "notes", dummy_renderer)
        client = SimpleNamespace(get_page=fetch)
        engine = SyncEngine(client, Mock(), {"notes": spec}, concurrency=2)
        catalog = {pid: {"section": "notes"} for pid in ("b", "a")}
        result = engine.fetch_pages_by_id(set(catalog), catalog)
        self.assertEqual(result["notes"], [{"id": "a"}, {"id": "b"}])

    def test_parallel_checkpoint_and_resume(self):
        paths = make_paths(self.make_tempdir("resume"))
        store = StateStore(paths, ["notes"])
        config = SimpleNamespace(paths=paths, checkpoint_interval=2, concurrency=2)
        state = store.empty_state()
        old = "2026-01-01T12:00:00Z"
        state["last_run"] = state["managed"]["notes"]["last_successful_sync_at"] = old
        options = RunOptions(True, True, "", None, False, "2026-06-01T12:00:00Z", None)
        pages = [{"id": str(i), "properties": {}, "last_edited_time": old} for i in range(3)]
        snapshot = MirrorSnapshot([], {"notes": pages}, LinkContext({}, {}, {}),
                                  {"notes": {}}, {"notes": []})
        barrier = threading.Barrier(2, timeout=3)
        def render(page, context):
            if barrier and page["id"] != "2":
                barrier.wait()
            return RenderedPage(Path(store.build_output_relpath("notes", page)).name, "body", ("a"*32,))
        renderer = Mock(side_effect=render)
        spec = SectionSpec("notes", "Notes", "source", "notes", renderer)
        def run(opts):
            return write_para_pages(config, store, snapshot, None, opts, state, [spec])
        saved = []
        save = store.save_state
        def capture(data):
            self.assertIs(threading.current_thread(), threading.main_thread())
            save(data)
            saved.append(store.load_state())
        with patch.object(store, "save_state", capture):
            self.assertEqual(run(options)["written"], 3)
        self.assertEqual([len(item["managed"]["notes"]["pages"]) for item in saved], [2, 3])
        for item in saved:
            self.assertEqual(item["last_run"], old)
            self.assertEqual(item["managed"]["notes"]["last_successful_sync_at"], old)
        barrier = None
        state = store.load_state()
        renderer.reset_mock()
        snapshot.managed_pages["notes"].clear()
        self.assertEqual(run(options)["skipped"], 3)
        renderer.assert_not_called()
        self.assertEqual(snapshot.managed_pages["notes"]["0"]["outgoing_refs"], ["a"*32])
        snapshot.referrer_ids.add("0")
        self.assertEqual(run(options)["written"], 1)
        self.assertEqual(run(replace(options, incremental=False))["written"], 3)
        with patch.object(store, "save_state") as saver:
            self.assertEqual(run(replace(options, limit=10))["written"], 3)
            saver.assert_not_called()
        engine = SyncEngine(FakeNotionClient(), store, {"notes": spec})
        engine.sync_mirror_state(snapshot, state, options, make_counts(), make_counts())
        self.assertEqual(store.load_state()["last_run"], options.sync_started_at)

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
