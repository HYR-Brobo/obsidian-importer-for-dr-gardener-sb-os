import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from notion_mirror.models import LinkContext, RenderContext
from notion_mirror.renderers.tasks import render_task


class TasksRendererTests(unittest.TestCase):
    def test_task_body_is_rendered_into_content_section(self) -> None:
        task_id = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        note_id = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

        page = {
            "id": task_id,
            "url": "https://www.notion.so/task",
            "properties": {
                "제목": {"title": [{"plain_text": "할 일 A", "annotations": {}}]},
                "완료": {"checkbox": False},
                "날짜": {"date": {"start": "2026-04-30"}},
            },
        }
        context = RenderContext(
            lookup={},
            link_context=LinkContext(
                local_by_page_id={},
                notes_by_slug={},
                future_by_page_id={note_id: "mirror/notes/linked-note"},
            ),
            block_children_provider=lambda block_id: [
                {
                    "id": f"{block_id}-p1",
                    "type": "paragraph",
                    "has_children": False,
                    "paragraph": {
                        "rich_text": [
                            {
                                "plain_text": "본문 노트",
                                "annotations": {},
                                "mention": {"type": "page", "page": {"id": note_id}},
                            }
                        ]
                    },
                }
            ],
            relation_property_provider=lambda _page_id, _property_id: [],
        )

        rendered = render_task(page, context)

        self.assertIn("## 내용", rendered.content)
        self.assertIn("[[mirror/notes/linked-note|본문 노트]]", rendered.content)
        self.assertIn(note_id, rendered.outgoing_refs)


if __name__ == "__main__":
    unittest.main()
