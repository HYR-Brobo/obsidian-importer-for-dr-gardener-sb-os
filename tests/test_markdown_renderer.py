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

    def test_video_tag_converted_to_embed_link(self) -> None:
        url = "https://www.youtube.com/watch?v=rnGzdSWGhro"
        result = enhanced_markdown_to_obsidian(f'<video src="{url}"></video>')
        self.assertEqual(result, f"![]({url})")
        self.assertNotIn("<video", result)

    def test_video_self_closing_tag_converted(self) -> None:
        url = "https://www.youtube.com/watch?v=rnGzdSWGhro"
        result = enhanced_markdown_to_obsidian(f'<video src="{url}"/>')
        self.assertEqual(result, f"![]({url})")
        self.assertNotIn("<video", result)

    def test_html_table_with_header_row_converted(self) -> None:
        md = '<table header-row="true">\n<tr>\n<td>이름</td>\n<td>나이</td>\n</tr>\n<tr>\n<td>홍길동</td>\n<td>30</td>\n</tr>\n</table>'
        result = enhanced_markdown_to_obsidian(md)
        self.assertIn("| 이름 | 나이 |", result)
        self.assertIn("| --- | --- |", result)
        self.assertIn("| 홍길동 | 30 |", result)
        self.assertNotIn("<table", result)

    def test_html_table_without_header_row_has_no_separator(self) -> None:
        md = "<table>\n<tr>\n<td>A</td>\n<td>B</td>\n</tr>\n</table>"
        result = enhanced_markdown_to_obsidian(md)
        self.assertIn("| A | B |", result)
        self.assertNotIn("| --- |", result)
        self.assertNotIn("<table", result)

    def test_html_table_pipe_in_cell_escaped(self) -> None:
        md = '<table header-row="true">\n<tr>\n<td>A|B</td>\n</tr>\n</table>'
        result = enhanced_markdown_to_obsidian(md)
        self.assertIn(r"A\|B", result)

    def test_span_color_tag_stripped(self) -> None:
        result = enhanced_markdown_to_obsidian('<span color="gray">**`레퍼런스`**</span>로 표시합니다.')
        self.assertIn("**`레퍼런스`**", result)
        self.assertNotIn("<span", result)

    def test_html_callout_converted_to_blockquote(self) -> None:
        md = '<callout color="gray">\n\t제목\n\t내용입니다.\n</callout>'
        result = enhanced_markdown_to_obsidian(md)
        self.assertIn("> 제목", result)
        self.assertIn("> 내용입니다.", result)
        self.assertNotIn("<callout", result)

    def test_html_callout_empty_lines_become_bare_blockquote(self) -> None:
        md = '<callout color="gray">\n\tA\n\n\tB\n</callout>'
        result = enhanced_markdown_to_obsidian(md)
        self.assertIn("> A", result)
        self.assertIn(">", result)
        self.assertIn("> B", result)

    def test_audio_tag_converted_to_embed_link(self) -> None:
        url = "https://example.com/podcast.mp3"
        result = enhanced_markdown_to_obsidian(f'<audio src="{url}"/>')
        self.assertEqual(result, f"![]({url})")
        self.assertNotIn("<audio", result)

    def test_audio_open_close_tag_converted(self) -> None:
        url = "https://example.com/sound.mp3"
        result = enhanced_markdown_to_obsidian(f'<audio src="{url}"></audio>')
        self.assertEqual(result, f"![]({url})")

    def test_bookmark_with_title_converted_to_link(self) -> None:
        result = enhanced_markdown_to_obsidian('<bookmark url="https://example.com" title="예제 사이트"/>')
        self.assertEqual(result, "[예제 사이트](https://example.com)")
        self.assertNotIn("<bookmark", result)

    def test_bookmark_without_title_uses_url_as_text(self) -> None:
        result = enhanced_markdown_to_obsidian('<bookmark url="https://example.com"/>')
        self.assertEqual(result, "[https://example.com](https://example.com)")
        self.assertNotIn("<bookmark", result)

    def test_file_block_converted_to_link(self) -> None:
        result = enhanced_markdown_to_obsidian('<file url="https://example.com/doc.pdf" name="문서.pdf"/>')
        self.assertEqual(result, "[문서.pdf](https://example.com/doc.pdf)")
        self.assertNotIn("<file", result)

    def test_pdf_block_converted_to_link(self) -> None:
        result = enhanced_markdown_to_obsidian('<pdf url="https://example.com/report.pdf"/>')
        self.assertEqual(result, "[PDF](https://example.com/report.pdf)")
        self.assertNotIn("<pdf", result)

    def test_user_mention_becomes_plain_text(self) -> None:
        result = enhanced_markdown_to_obsidian('<mention type="user" id="abc123">@홍길동</mention>')
        self.assertEqual(result, "@홍길동")
        self.assertNotIn("<mention", result)

    def test_date_mention_becomes_plain_text(self) -> None:
        result = enhanced_markdown_to_obsidian('<mention type="date" start="2025-01-01">2025년 1월 1일</mention>')
        self.assertEqual(result, "2025년 1월 1일")
        self.assertNotIn("<mention", result)

    def test_database_mention_becomes_plain_text(self) -> None:
        result = enhanced_markdown_to_obsidian('<mention type="database" id="xyz">내 데이터베이스</mention>')
        self.assertEqual(result, "내 데이터베이스")
        self.assertNotIn("<mention", result)

    def test_columns_block_flattened_with_separator(self) -> None:
        md = "<columns>\n<column>\n# 1주차\n내용A\n</column>\n<column>\n# 2주차\n내용B\n</column>\n</columns>"
        result = enhanced_markdown_to_obsidian(md)
        self.assertIn("# 1주차", result)
        self.assertIn("# 2주차", result)
        self.assertIn("---", result)
        self.assertNotIn("<columns>", result)
        self.assertNotIn("<column>", result)

    def test_columns_single_column_no_separator(self) -> None:
        md = "<columns>\n<column>\n내용\n</column>\n</columns>"
        result = enhanced_markdown_to_obsidian(md)
        self.assertIn("내용", result)
        self.assertNotIn("---", result)
        self.assertNotIn("<columns>", result)

    def test_page_mention_in_markdown_still_resolves_to_wikilink(self) -> None:
        page_id = normalize_notion_page_id("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
        link_context = make_link_context(local={page_id: "notes/target"})
        result = enhanced_markdown_to_obsidian(
            f'<mention type="page" id="{page_id}">대상 페이지</mention>',
            link_context=link_context,
        )
        self.assertIn("[[notes/target", result)
        self.assertNotIn("<mention", result)


if __name__ == "__main__":
    unittest.main()
