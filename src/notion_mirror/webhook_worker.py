"""Durable webhook queue. Keep enqueue imports standard-library only."""
import json
import os
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import UUID

from notion_mirror.locking import exclusive

ROOT = Path(__file__).resolve().parents[2]


def read_queue(directory):
    path = directory / "pending.json"
    return json.loads(path.read_text("utf8")) if path.exists() else {}


def save_queue(directory, entries):
    tmp = directory / "pending.tmp"
    tmp.write_text(json.dumps(entries), "utf8")
    tmp.replace(directory / "pending.json")


def alive(path):
    try:
        pid = int(path.read_text())
        if pid <= 0:
            return False
        if os.name == "nt":
            output = subprocess.check_output(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                creationflags=subprocess.CREATE_NO_WINDOW, timeout=2)
            return str(pid).encode() in output.split()
        os.kill(pid, 0)
        return True
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def enqueue(directory, page_id, event_type="", spawn=True):
    try:
        pid = UUID(page_id).hex
    except ValueError:
        return
    with exclusive(directory / "queue.lock"):
        entries = read_queue(directory)
        now = time.time()
        entry = entries.setdefault(pid, dict(first_seen=now, attempts=0))
        if "retry_at" in entry:
            entry.clear()
            entry.update(first_seen=now, attempts=0)
        entry.update(last_seen=now, event_type=event_type)
        save_queue(directory, entries)
        marker = directory / "runner.pid"
        if not spawn or alive(marker):
            return
        windows = os.name == "nt"
        python = ROOT / ".venv" / ("Scripts/python.exe" if windows else "bin/python")
        flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP |
                 subprocess.CREATE_NO_WINDOW) if windows else 0
        child = subprocess.Popen(
            [python if python.exists() else sys.executable,
             ROOT / "scripts/webhook_runner.py", "--queue-dir", directory],
            creationflags=flags, start_new_session=not windows, close_fds=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        marker.write_text(str(child.pid))


def ready(entries, now, debounce, maximum):
    return {pid: row for pid, row in entries.items()
            if now >= row.get("retry_at", 0) and
            ("retry_at" in row or now - row["last_seen"] >= debounce
             or now - row["first_seen"] >= maximum)}


def finish(entries, batch, failed, now):
    for pid, row in batch.items():
        if entries.get(pid) != row:  # new edit during fetch
            continue
        attempts = row["attempts"] + 1
        if failed and attempts < 3:
            entries[pid] = dict(row, attempts=attempts, retry_at=now + 2 ** attempts)
        else:
            entries.pop(pid)


def _markdown_paths(paths):
    unique = {}
    for path in paths:
        path = path.replace("\\", "/")
        if not path.lower().endswith(".md"):
            continue
        if not path.startswith("mirror/"):
            path = "mirror/" + path
        if path.lower() != "mirror/log.md":
            unique[path] = None
    return list(unique)


def build_post_sync_args(
    python_exe: str, script_path: str,
    updated_paths: list[str] | tuple[str, ...],
    deleted_paths: list[str] | tuple[str, ...],
) -> list[str] | None:
    updated = _markdown_paths(updated_paths)
    deleted = _markdown_paths(deleted_paths)
    if not updated and not deleted:
        return None
    args = [python_exe, script_path, "index", "--json"]
    if updated:
        args.extend(["--paths", *updated])
    if deleted:
        args.extend(["--deleted", *deleted])
    return args


def run_post_sync_index(sync_result, settings) -> str:
    if not settings:
        return "skipped"
    try:
        python, script, timeout = settings
        args = build_post_sync_args(python, script, sync_result.updated_paths, sync_result.deleted_paths)
        if not args:
            return "skipped"
        subprocess.run(
            args, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            env={**os.environ, "PYTHONUTF8": "1"},
            capture_output=True, text=True, timeout=timeout, check=True,
        )
        return "ok"
    except Exception as exc:
        return f"err:{type(exc).__name__}"


def _index_status(result, post_sync):
    if post_sync is None or result is None or result.errors != 0:
        return "skipped"
    try:
        if not (result.updated_paths or result.deleted_paths):
            return "skipped"
        status = post_sync(result)
        return status if isinstance(status, str) and status else "ok"
    except Exception as exc:
        return f"err:{type(exc).__name__}"


@contextmanager
def _acquire_runner_lock(path, lock_wait):
    # The previous runner may have removed its PID while still holding the lock.
    deadline = time.monotonic() + max(0.0, float(lock_wait))
    with ExitStack() as stack:
        while True:
            try:
                stack.enter_context(exclusive(path, wait=False))
                break
            except BlockingIOError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise
                time.sleep(min(0.05, remaining))
        yield


def run(directory, sync, timing, post_sync=None, lock_wait=2.0):
    debounce, maximum, idle = timing
    marker = directory / "runner.pid"
    empty_since = None
    with _acquire_runner_lock(directory / "runner.lock", lock_wait):
        try:
            with exclusive(directory / "queue.lock"):
                marker.write_text(str(os.getpid()))
            while True:
                with exclusive(directory / "queue.lock"):
                    entries = read_queue(directory)
                    now = time.time()
                    if entries:
                        empty_since = None
                    else:
                        empty_since = empty_since or now
                        if now - empty_since >= idle:
                            marker.unlink(missing_ok=True)
                            return
                    # Keep the batch on disk until acknowledged for crash recovery.
                    batch = ready(entries, now, debounce, maximum)
                if not batch:
                    time.sleep(0.25)
                    continue
                try:
                    sync_result = sync(list(batch), prune=True)
                    failed = sync_result.errors > 0
                except Exception:
                    failed = True
                index_status = "skipped" if failed else _index_status(sync_result, post_sync)
                with exclusive(directory / "queue.lock"):
                    entries = read_queue(directory)
                    finish(entries, batch, failed, time.time())
                    save_queue(directory, entries)
                with (directory / "webhook.log").open("a", encoding="utf8") as log:
                    print(time.strftime("%Y-%m-%d %H:%M:%S"),
                          f"batch={len(batch)} failed={failed} pending={len(entries)} index={index_status}",
                          file=log)
        finally:
            with exclusive(directory / "queue.lock"):
                if marker.exists() and marker.read_text() == str(os.getpid()):
                    marker.unlink()
