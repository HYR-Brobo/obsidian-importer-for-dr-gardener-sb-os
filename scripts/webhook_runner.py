import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from notion_mirror.webhook_worker import ROOT, run, run_post_sync_index

parser = argparse.ArgumentParser()
parser.add_argument("--queue-dir", type=Path, default=ROOT / ".webhook_runtime")
from notion_mirror.app import run_targeted_sync
from notion_mirror.config import post_sync_index_settings, webhook_timing

args = parser.parse_args()
settings = post_sync_index_settings()
try:
    run(args.queue_dir, run_targeted_sync, webhook_timing(),
        post_sync=(lambda res: run_post_sync_index(res, settings)) if settings else None)
except BlockingIOError:
    pass
