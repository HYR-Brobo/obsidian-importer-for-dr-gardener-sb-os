import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from notion_mirror.link_index import normalize_notion_page_id
from notion_mirror.markdown_renderer import enhanced_markdown_to_obsidian, rich_text_to_md
from notion_mirror.models import LinkContext


def rich_text(text: str, *, page_id: str | None = None) -> dict:
    item = {
        "plain_text": text,
        "annotations": {},
    }
    if page_id is not None:
        item["mention"] = {"type": "page", "page": {"id": page_id}}
    return item


def make_link_context(**kwargs) -> LinkContext:
    return LinkContext(
        local_by_page_id=kwargs.get("local", {}),
        notes_by_slug=kwargs.get("slugs", {}),
        future_by_page_id=kwargs.get("future", {}),
    )


class RichTextToMdTests(unittest.TestCase):
    def test_notion_page_mention_becomes_obsidian_link(self) -> None:
        page_id = normalize_notion_page_id("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
        link_context = make_link_context(future={page_id: "mirror/notes/related-note"})

        markdown = rich_text_to_md(
            [rich_text("관련 노트", page_id=page_id)],
            link_context=link_context,
        )

        self.assertEqual(markdown, "[[mirror/notes/related-note|관련 노트]]")

    def test_notion_page_mention_sanitizes_obsidian_alias_reserved_chars(self) -> None:
        page_id = normalize_notion_page_id("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
        link_context = make_link_context(future={page_id: "mirror/notes/related-note"})

        markdown = rich_text_to_md(
            [rich_text('(1) SF 단편 영화 "R\'ha" | [Presented] by DUST', page_id=page_id)],
            link_context=link_context,
        )

        self.assertEqual(
            markdown,
            '[[mirror/notes/related-note|(1) SF 단편 영화 "R\'ha" ｜ ［Presented］ by DUST]]',
        )

    def test_external_link_escapes_markdown_link_text_and_wraps_url(self) -> None:
        markdown = rich_text_to_md(
            [
                {
                    "plain_text": "Docs [draft]",
                    "annotations": {},
                    "href": "https://example.com/a(b)",
                }
            ]
        )

        self.assertEqual(markdown, r"[Docs \[draft\]](<https://example.com/a(b)>)")


class EnhancedMarkdownToObsidianTests(unittest.TestCase):
    def test_empty_block_becomes_blank_line(self) -> None:
        result = enhanced_markdown_to_obsidian("위\n<empty-block/>\n아래")
        self.assertIn("\n\n", result)
        self.assertNotIn("<empty-block/>", result)

    def test_color_attribute_removed(self) -> None:
        result = enhanced_markdown_to_obsidian('**1. Story** {color="gray_bg"}')
        self.assertEqual(result, "**1. Story**")

    def test_unknown_tag_removed(self) -> None:
        result = enhanced_markdown_to_obsidian('전\n<unknown url="https://notion.so/x" alt="button"/>\n후')
        self.assertNotIn("<unknown", result)
        self.assertIn("전", result)
        self.assertIn("후", result)

    def test_callout_fence_converted(self) -> None:
        md = '::: callout icon="💡"\n중요한 내용\n:::'
        result = enhanced_markdown_to_obsidian(md)
        self.assertIn("> 💡 중요한 내용", result)
        self.assertNotIn(":::", result)

    def test_mention_page_url_converted_to_wikilink(self) -> None:
        page_id = normalize_notion_page_id("35df8223-b30b-80a0-819d-e9427e486c7b")
        link_context = make_link_context(local={page_id: "notes/target-note"})
        md = f'텍스트 <mention-page url="https://www.notion.so/35df8223b30b80a0819de9427e486c7b"/> 끝'

        result = enhanced_markdown_to_obsidian(md, link_context=link_context)

        self.assertIn("[[notes/target-note", result)
        self.assertNotIn("<mention-page", result)

    def test_mention_page_url_tracks_reference_ids(self) -> None:
        page_id = normalize_notion_page_id("35df8223-b30b-80a0-819d-e9427e486c7b")
        reference_ids: set[str] = set()
        md = '<mention-page url="https://www.notion.so/35df8223b30b80a0819de9427e486c7b"/>'

        enhanced_markdown_to_obsidian(md, reference_ids=reference_ids)

        self.assertIn(page_id, reference_ids)

    def test_expand_toggles_converts_details_to_heading(self) -> None:
        md = "<details><summary>접힌 제목</summary>내용입니다.</details>"
        result = enhanced_markdown_to_obsidian(md, expand_toggles=True)
        self.assertIn("## 접힌 제목", result)
        self.assertIn("내용입니다.", result)
        self.assertNotIn("<details>", result)

    def test_no_expand_toggles_keeps_details_tag(self) -> None:
        md = "<details><summary>접힌 제목</summary>내용입니다.</details>"
        result = enhanced_markdown_to_obsidian(md, expand_toggles=False)
        self.assertIn("<details>", result)


if __name__ == "__main__":
    unittest.main()
