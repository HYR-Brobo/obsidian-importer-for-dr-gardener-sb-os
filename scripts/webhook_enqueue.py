import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from notion_mirror.webhook_worker import ROOT, enqueue, run

parser = argparse.ArgumentParser()
parser.add_argument("--queue-dir", type=Path, default=ROOT / ".webhook_runtime")
parser.add_argument("--page-id", required=True)
parser.add_argument("--event-type", default="")
parser.add_argument("--no-spawn", action="store_true")
args = parser.parse_args()
enqueue(args.queue_dir, args.page_id, args.event_type, not args.no_spawn)
