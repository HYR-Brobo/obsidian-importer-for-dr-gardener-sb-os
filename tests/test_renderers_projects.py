import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from notion_mirror.models import LinkContext, RenderContext
from notion_mirror.renderers.projects import render_project


class ProjectsRendererTests(unittest.TestCase):
    def test_project_body_is_rendered_into_memo_section(self) -> None:
        project_id = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        note_id = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
        page = {
            "id": project_id,
            "url": "https://www.notion.so/project",
            "properties": {
                "이름": {"title": [{"plain_text": "프로젝트 A", "annotations": {}}]},
                "상태": {"status": {"name": "진행중"}},
                "노트": {
                    "type": "relation",
                    "has_more": False,
                    "relation": [{"id": note_id}],
                },
            },
        }
        context = RenderContext(
            lookup={
                note_id: {
                    "title": "연결 노트",
                    "target": "mirror/notes/linked-note",
                }
            },
            link_context=LinkContext(local_by_page_id={}, notes_by_slug={}, future_by_page_id={}),
            block_children_provider=lambda block_id: [
                {
                    "id": f"{block_id}-p1",
                    "type": "paragraph",
                    "has_children": False,
                    "paragraph": {"rich_text": [{"plain_text": "본문 메모", "annotations": {}}]},
                }
            ],
            relation_property_provider=lambda _page_id, _property_id: [],
        )

        rendered = render_project(page, context)

        self.assertIn("## 메모", rendered.content)
        self.assertIn("본문 메모", rendered.content)
        self.assertIn("[[mirror/notes/linked-note|연결 노트]]", rendered.content)


if __name__ == "__main__":
    unittest.main()
