#!/usr/bin/env python3
"""
fetch.py — Notion → Obsidian mirror 복사

사용법:
  python fetch.py        # 없는 파일만 추가 (diary + diarybooks + PARA)
  python fetch.py --all  # 전체 덮어쓰기 (diary + diarybooks + PARA)
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = PROJECT_ROOT / "src"

if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from notion_mirror.app import main


if __name__ == "__main__":
    main()
