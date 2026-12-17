import io
import json
import os
import runpy
import subprocess
import sys
import threading
import time
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from notion_mirror.app import run_targeted_sync
from notion_mirror.cli_surface import parse_args
from notion_mirror.locking import exclusive
from notion_mirror.models import MirrorPaths, RenderedPage, SectionSpec
from notion_mirror.notion_client import NotionClient
from notion_mirror.config import post_sync_index_settings
from notion_mirror.webhook_worker import (
    build_post_sync_args, enqueue, finish, read_queue, ready, run, run_post_sync_index,
)


class WebhookTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_build_post_sync_args(self):
        args = build_post_sync_args(
            "py", "script", [r"notes\b.md", "mirror/a.MD", "notes/b.md", "", "log.md"],
            ["a.MD", "mirror/a.MD", "x.txt", "mirror/log.md"])
        self.assertEqual(args, ["py", "script", "index", "--json", "--paths",
                                "mirror/notes/b.md", "mirror/a.MD", "--deleted", "mirror/a.MD"])
        self.assertIsNone(build_post_sync_args("py", "script", ("", "log.md"), ("a.png",)))

    def test_post_sync_hook_and_error_isolation(self):
        for errors, updated, deleted, effect, expected in [
            (0, ["a.md"], [], None, "ok"),
            (0, [], ["b.md"], RuntimeError(), "err:RuntimeError"),
            (0, [], [], None, "skipped"),
            (1, ["a.md"], [], None, "skipped"),
        ]:
            with self.subTest(expected=expected, errors=errors):
                pid = uuid4().hex
                enqueue(self.root, pid, spawn=False)
                if errors:
                    # Start on the last attempt to avoid waiting for retry backoff.
                    path = self.root / "pending.json"
                    entries = read_queue(self.root)
                    entries[pid]["attempts"] = 2
                    path.write_text(json.dumps(entries), "utf8")
                result = SimpleNamespace(errors=errors, updated_paths=updated, deleted_paths=deleted)
                hook = Mock(return_value=None, side_effect=effect)
                run(self.root, Mock(return_value=result), (0, 0, 0), post_sync=hook)
                if expected == "skipped":
                    hook.assert_not_called()
                else:
                    hook.assert_called_once_with(result)
                self.assertFalse(read_queue(self.root))
                line = (self.root / "webhook.log").read_text("utf8").splitlines()[-1]
                self.assertIn(f"failed={bool(errors)} pending=0 index={expected}", line)

    @patch("subprocess.run")
    def test_run_post_sync_index(self, launch):
        result = SimpleNamespace(updated_paths=[], deleted_paths=[])
        settings = ("py", "script", 5)
        self.assertEqual(run_post_sync_index(result, settings), "skipped")
        result.deleted_paths.append("a.md")
        self.assertEqual(run_post_sync_index(result, None), "skipped")
        launch.assert_not_called()
        self.assertEqual(run_post_sync_index(result, settings), "ok")
        launch.assert_called_once_with(
            ["py", "script", "index", "--json", "--deleted", "mirror/a.md"],
            env={**os.environ, "PYTHONUTF8": "1"}, timeout=5, check=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            capture_output=True, text=True)
        for exc in (subprocess.TimeoutExpired("py", 5), subprocess.CalledProcessError(1, "py")):
            launch.side_effect = exc
            self.assertEqual(run_post_sync_index(result, settings), f"err:{type(exc).__name__}")

    def test_runner_lock_retry(self):
        path = self.root / "runner.lock"
        with exclusive(path):
            for wait in (0, 0.05):
                with self.assertRaises(BlockingIOError):
                    run(self.root, Mock(), (0, 0, 0), lock_wait=wait)
        locked = threading.Event()

        def hold():
            with exclusive(path):
                locked.set()
                time.sleep(0.2)

        thread = threading.Thread(target=hold)
        thread.start()
        self.addCleanup(thread.join)
        self.assertTrue(locked.wait(2))
        enqueue(self.root, uuid4().hex, spawn=False)
        sync = Mock(return_value=SimpleNamespace(errors=0))
        run(self.root, sync, (0, 0, 0), lock_wait=1.5)
        sync.assert_called_once()
        self.assertFalse((self.root / "runner.pid").exists())

    @patch("notion_mirror.config.load_project_env")
    @patch.dict(os.environ, clear=True)
    def test_post_sync_config(self, load):
        self.assertIsNone(post_sync_index_settings())
        os.environ.update(POST_SYNC_INDEX_PYTHON=" py ", POST_SYNC_INDEX_SCRIPT=" ")
        self.assertIsNone(post_sync_index_settings())
        os.environ["POST_SYNC_INDEX_SCRIPT"] = " script "
        self.assertEqual(post_sync_index_settings(), ("py", "script", 120.0))
        os.environ["POST_SYNC_INDEX_TIMEOUT_SECONDS"] = "-1"
        self.assertEqual(post_sync_index_settings(), ("py", "script", 1.0))
        load.assert_called()

    def test_lock(self):
        path = self.root / ".sync.lock"
        with exclusive(path):
            with self.assertRaises(BlockingIOError), exclusive(path, wait=False):
                pass
        with exclusive(path, wait=False):
            pass

    def test_queue(self):
        pid = uuid4()
        with patch("time.time", side_effect=[1, 100]):
            enqueue(self.root, str(pid), spawn=False)
            enqueue(self.root, pid.hex, spawn=False)
        entries = read_queue(self.root)
        self.assertFalse(ready(entries, 110, 30, 120))
        self.assertTrue(ready(entries, 130, 30, 200))
        for now in [121, 123, 127]:
            batch = ready(entries, now, 30, 120)
            self.assertIn(pid.hex, batch)
            finish(entries, batch, True, now)
            self.assertFalse(ready(entries, now + 1, 30, 120))
        self.assertFalse(entries)

    def test_cli(self):
        args = ["--page-id", str(uuid4())]
        self.assertEqual(len(parse_args(args * 2 + ["--delete"]).page_id), 2)
        with patch("sys.stderr", io.StringIO()):
            for flag in ("--test", "--all", "--day", "--week", "--3day"):
                with self.assertRaises(SystemExit):
                    parse_args(args + [flag])

    def test_http(self):
        client = NotionClient("placeholder")
        response = requests.Response()
        client.get_page = Mock(side_effect=requests.HTTPError(response=response))
        response.status_code = 404
        self.assertIsNone(client.get_page_or_none("id"))
        for response.status_code in [401, 403, 500]:
            with self.assertRaises(requests.HTTPError):
                client.get_page_or_none("id")

    @patch("notion_mirror.app.load_config")
    @patch("notion_mirror.app.build_section_specs")
    @patch("notion_mirror.app.NotionClient")
    def test_target(self, client, specs, config):
        m = self.root / "mirror"
        state = m / ".state.json"
        paths = MirrorPaths(self.root, m, m / "diary", m / "log.md", state)
        config.return_value = SimpleNamespace(paths=paths, notion_api_key="placeholder")
        a, b, source = [uuid4().hex for _ in range(3)]

        def render(page, context):
            return RenderedPage("", str(a in context.lookup), (a,) if page["id"] == b else ())

        specs.return_value = {"notes": SectionSpec("notes", "", source, "notes", render)}
        pages = {i: dict(id=i, parent=dict(data_source_id=source), properties={}) for i in (a, b)}
        client.return_value.get_page_or_none.side_effect = pages.get
        old = run_targeted_sync([a, b]).updated_paths[0]
        data = json.loads(state.read_text("utf8"))
        data["managed"]["notes"]["last_successful_sync_at"] = "cursor"
        state.write_text(json.dumps(data))
        pages[a]["properties"]["제목"] = {"title": [{"plain_text": "renamed"}]}
        result = run_targeted_sync([a])
        self.assertEqual(len(result.updated_paths), 2)
        self.assertFalse((m / old).exists())
        pages.pop(a)
        result = run_targeted_sync([a], prune=True)
        self.assertEqual(len(result.deleted_paths), 1)
        self.assertEqual((m / result.updated_paths[0]).read_text(), "False")
        self.assertEqual(json.loads(state.read_text("utf8"))["managed"]["notes"]["last_successful_sync_at"], "cursor")
        pages[b]["in_trash"] = True
        self.assertEqual(len(run_targeted_sync([b], True).deleted_paths), 1)
        self.assertEqual(run_targeted_sync([a]).skipped_page_ids, [a])

    def test_router(self):
        if not os.getenv("TEST_HERMES_ROUTER"):
            self.skipTest("set TEST_HERMES_ROUTER to the local router script")
        with patch.dict(os.environ, HERMES_HOME=str(self.root)):
            main = runpy.run_path(os.environ["TEST_HERMES_ROUTER"])["main"]
        g = main.__globals__
        g.update(token=lambda: True, log=Mock(), youtube_branch=Mock(),
                 query_all=Mock(side_effect=RuntimeError()))
        for key, branch in [("NOTE_PARENTS", "youtube_branch"), ("TODO_PARENTS", "query_all")]:
            event = dict(type="page.content_updated", entity=dict(id=str(uuid4())),
                         data=dict(parent=dict(id=next(iter(g[key])))))
            with patch("sys.stdin", io.StringIO(json.dumps(event))), patch("sys.stdout", io.StringIO()), \
                    patch("subprocess.run", side_effect=OSError()) as launch, self.assertRaises(SystemExit):
                main()
            launch.assert_called_once()
            g[branch].assert_called_once()
        with patch("subprocess.run") as launch:
            g["mirror_branch"](str(uuid4()), "page.deleted", set())
            g["mirror_branch"](str(uuid4()), "page.created", set())
            launch.assert_called_once()
