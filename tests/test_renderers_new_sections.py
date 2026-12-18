import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from notion_mirror.models import LinkContext, RenderContext
from notion_mirror.renderers.books import render_book
from notion_mirror.renderers.daily import render_daily
from notion_mirror.renderers.diary import render_diary
from notion_mirror.renderers.notes import render_note
from notion_mirror.renderers.routines import render_routine
from notion_mirror.renderers.tasks import render_task

AREA = "a" * 32
TASK = "b" * 32
NOTE = "c" * 32
BOOK = "d" * 32
MOOD = "e" * 32
DAILY = "f" * 32
ROUTINE = "1" * 32


def title(text, key="이름"):
    return {key: {"type": "title", "title": [{"plain_text": text, "annotations": {}}]}}


def rel(*ids):
    return {"type": "relation", "relation": [{"id": i} for i in ids], "has_more": False}


def context(titles=None):
    lookup = {
        AREA: {"title": "건강", "target": "mirror/areas/건강"},
        TASK: {"title": "스트레칭", "target": "mirror/tasks/스트레칭"},
        NOTE: {"title": "스택", "target": "mirror/notes/스택"},
        BOOK: {"title": "책A", "target": "mirror/books/책A"},
        DAILY: {"title": "2026-12-17", "target": "mirror/daily/2026-12-17"},
        ROUTINE: {"title": "아침 운동", "target": "mirror/routines/아침-운동"},
    }
    return RenderContext(
        lookup=lookup,
        link_context=LinkContext(local_by_page_id={}, notes_by_slug={}, future_by_page_id={}),
        block_children_provider=lambda _id: [],
        relation_property_provider=lambda _p, _q: [],
        page_title_provider=lambda pid: (titles or {}).get(pid, ""),
    )


class NewSectionRendererTests(unittest.TestCase):
    def test_routine(self):
        page = {"id": ROUTINE, "url": "u", "properties": {
            **title("아침 운동"),
            "루틴 유형": {"status": {"name": "습관"}},
            "상태": {"status": {"name": "진행 중"}},
            "반복 간격": {"select": {"name": "주 (날짜 고정)"}},
            "반복 빈도": {"number": 1},
            "반복 요일": {"multi_select": [{"name": "월요일"}, {"name": "수요일"}]},
            "반복 시작일": {"date": {"start": "2026-12-01"}},
            "영역 · 자원": rel(AREA),
            "생성된 반복 할 일": rel(TASK),
        }}
        out = render_routine(page, context())
        self.assertIn('routine_type: "습관"', out.content)
        self.assertIn('weekdays: ["월요일", "수요일"]', out.content)
        self.assertIn("[[mirror/areas/건강|건강]]", out.content)
        self.assertIn("[[mirror/tasks/스트레칭|스트레칭]]", out.content)
        self.assertEqual({AREA, TASK}, set(out.outgoing_refs))

    def test_daily_summary(self):
        page = {"id": DAILY, "url": "u", "properties": {
            **title("2026-12-17"),
            "날짜": {"date": {"start": "2026-12-17"}},
            "노트": rel(NOTE),
            "책": rel(BOOK),
        }}
        out = render_daily(page, context())
        self.assertTrue(out.filename.startswith("2026-12-17_"))
        self.assertIn("linked_notes: 1", out.content)
        self.assertIn("[[mirror/books/책A|책A]]", out.content)

    def test_task_routine_and_highlight(self):
        page = {"id": TASK, "url": "u", "properties": {
            **title("스트레칭"),
            "완료": {"checkbox": False},
            "오늘의 하이라이트": {"checkbox": True},
            "URL": {"url": "https://x"},
            "루틴": rel(ROUTINE),
        }}
        out = render_task(page, context())
        self.assertIn("highlight: true", out.content)
        self.assertIn('url: "https://x"', out.content)
        self.assertIn("[[mirror/routines/아침-운동|아침 운동]]", out.content)

    def test_note_pinned_and_daily(self):
        page = {"id": NOTE, "url": "u", "properties": {
            **title("스택"),
            "노트 상태": {"status": {"name": "구조 노트"}},
            "고정하기": {"checkbox": True},
            "일별 요약": rel(DAILY),
        }}
        out = render_note(page, context())
        self.assertIn("pinned: true", out.content)
        self.assertIn("## 일별 요약", out.content)
        self.assertIn("[[mirror/daily/2026-12-17|2026-12-17]]", out.content)

    def test_book_fields(self):
        page = {"id": BOOK, "url": "u", "properties": {
            **title("책A"),
            "상태": {"status": {"name": "읽음"}},
            "구조화 상태": {"status": {"name": "구조화 완료"}},
            "저자": {"rich_text": [{"plain_text": "저자1", "annotations": {}}]},
            "평점": {"select": {"name": "★★★★"}},
            "컬렉션": {"multi_select": [{"name": "철학 🤔"}]},
            "전체 페이지": {"number": 300},
            "읽은 페이지": {"number": 120},
            "완독한 날": {"date": {"start": "2026-12-01"}},
        }}
        out = render_book(page, context())
        self.assertIn('author: "저자1"', out.content)
        self.assertIn('structure_status: "구조화 완료"', out.content)
        self.assertIn("total_pages: 300", out.content)
        self.assertIn("| 페이지 | 120 / 300 |", out.content)

    def test_diary_mood_uses_title_provider(self):
        page = {"id": "9" * 32, "url": "u", "properties": {
            **title("일기", key="제목"),
            "날짜": {"date": {"start": "2026-12-17"}},
            "기분": rel(MOOD),
        }}
        out = render_diary(page, context({MOOD: "평온"}))
        self.assertIn('mood: ["평온"]', out.content)
        self.assertIn("**기분:** 평온", out.content)


if __name__ == "__main__":
    unittest.main()
