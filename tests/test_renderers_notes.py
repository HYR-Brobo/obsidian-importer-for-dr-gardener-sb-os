import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from notion_mirror.models import LinkContext, RenderContext
from notion_mirror.renderers.notes import render_note


class NotesRendererTests(unittest.TestCase):
    def test_stack_note_expands_toggles_and_converts_mentions(self) -> None:
        page_id = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        related_page_id = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

        def block_children(block_id: str) -> list[dict]:
            if block_id == page_id:
                return [
                    {
                        "id": "toggle-1",
                        "type": "toggle",
                        "has_children": True,
                        "toggle": {"rich_text": [{"plain_text": "개요", "annotations": {}}]},
                    }
                ]
            if block_id == "toggle-1":
                return [
                    {
                        "id": "paragraph-1",
                        "type": "paragraph",
                        "has_children": False,
                        "paragraph": {
                            "rich_text": [
                                {
                                    "plain_text": "관련 노트",
                                    "annotations": {},
                                    "mention": {"type": "page", "page": {"id": related_page_id}},
                                }
                            ]
                        },
                    }
                ]
            return []

        page = {
            "id": page_id,
            "url": "https://www.notion.so/note",
            "properties": {
                "제목": {"title": [{"plain_text": "스택 노트", "annotations": {}}]},
                "노트 상태": {"status": {"name": "스택 노트"}},
                "분류": {"select": {"name": "생각"}},
                "생성 일시": {"created_time": "2026-04-20T10:00:00Z"},
            },
        }
        context = RenderContext(
            lookup={},
            link_context=LinkContext(
                local_by_page_id={},
                notes_by_slug={},
                future_by_page_id={related_page_id: "mirror/notes/related"},
            ),
            block_children_provider=block_children,
            relation_property_provider=lambda _page_id, _property_id: [],
        )

        rendered = render_note(page, context)

        self.assertIn("### 개요", rendered.content)
        self.assertIn("[[mirror/notes/related|관련 노트]]", rendered.content)


if __name__ == "__main__":
    unittest.main()
