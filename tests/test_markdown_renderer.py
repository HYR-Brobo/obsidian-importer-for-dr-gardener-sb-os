import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from notion_mirror.link_index import normalize_notion_page_id
from notion_mirror.markdown_renderer import block_to_md, rich_text_to_md
from notion_mirror.models import LinkContext


def rich_text(text: str, *, page_id: str | None = None) -> dict:
    item = {
        "plain_text": text,
        "annotations": {},
    }
    if page_id is not None:
        item["mention"] = {"type": "page", "page": {"id": page_id}}
    return item


class MarkdownRendererTests(unittest.TestCase):
    def test_callout_with_null_icon_uses_default_emoji(self) -> None:
        block = {
            "type": "callout",
            "callout": {
                "icon": None,
                "rich_text": [rich_text("안내 문구")],
            },
        }

        self.assertEqual(block_to_md(block), "> 💡 안내 문구\n")

    def test_notion_page_mention_becomes_obsidian_link(self) -> None:
        page_id = normalize_notion_page_id("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
        link_context = LinkContext(
            local_by_page_id={},
            notes_by_slug={},
            future_by_page_id={page_id: "mirror/notes/related-note"},
        )

        markdown = rich_text_to_md(
            [rich_text("관련 노트", page_id=page_id)],
            link_context=link_context,
        )

        self.assertEqual(markdown, "[[mirror/notes/related-note|관련 노트]]")


if __name__ == "__main__":
    unittest.main()
