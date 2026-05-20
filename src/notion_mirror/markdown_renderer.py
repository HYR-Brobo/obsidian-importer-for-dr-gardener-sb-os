from __future__ import annotations

import re
import sys

from notion_mirror import messages
from notion_mirror.link_index import extract_notion_page_id, normalize_notion_page_id, resolve_obsidian_page_link
from notion_mirror.models import LinkContext, Page, RenderContext
from notion_mirror.obsidian_format import format_markdown_link


def extract_rich_text_reference_id(rt: dict) -> str | None:
    href_page_id = extract_notion_page_id(rt.get("href", ""))
    if href_page_id:
        return href_page_id

    mention = rt.get("mention") or {}
    mention_type = mention.get("type")
    if mention_type == "page":
        return normalize_notion_page_id((mention.get("page") or {}).get("id", ""))

    return None


def rich_text_to_md(
    rich_texts: list[dict],
    link_context: LinkContext | None = None,
    reference_ids: set[str] | None = None,
) -> str:
    parts: list[str] = []
    for rt in rich_texts:
        plain_text = rt.get("plain_text", "")
        annotations = rt.get("annotations", {})
        href = rt.get("href")
        reference_id = extract_rich_text_reference_id(rt)
        if reference_id and reference_ids is not None:
            reference_ids.add(reference_id)
        text = resolve_obsidian_page_link(plain_text, reference_id or "", link_context)
        if text is None:
            if href:
                text = format_markdown_link(plain_text, href)
            else:
                text = plain_text
        if annotations.get("bold"):
            text = f"**{text}**"
        if annotations.get("italic"):
            text = f"*{text}*"
        if annotations.get("strikethrough"):
            text = f"~~{text}~~"
        if annotations.get("code"):
            text = f"`{text}`"
        parts.append(text)
    return "".join(parts)


def render_page_body(
    page: Page,
    context: RenderContext,
    *,
    suppress_errors: bool = False,
    expand_toggles: bool = False,
    reference_ids: set[str] | None = None,
) -> str:
    try:
        enhanced_md = context.markdown_provider(page["id"])
        return enhanced_markdown_to_obsidian(
            enhanced_md,
            link_context=context.link_context,
            expand_toggles=expand_toggles,
            reference_ids=reference_ids,
        )
    except Exception as exc:
        if suppress_errors:
            print(
                messages.PAGE_RENDER_ERROR.format(
                    page_id=page.get("id", ""),
                    error=exc,
                ),
                file=sys.stderr,
            )
            return ""
        raise


def enhanced_markdown_to_obsidian(
    markdown: str,
    link_context: LinkContext | None = None,
    expand_toggles: bool = False,
    reference_ids: set[str] | None = None,
) -> str:
    """Convert Enhanced Markdown (Notion-flavored) to Obsidian-compatible markdown."""
    # 인라인 태그 제거
    markdown = re.sub(r'<empty-block\s*/?>', '\n', markdown)
    markdown = re.sub(r'<unknown[^>]*/>', '', markdown)
    markdown = re.sub(r'\s*\{color="[^"]*"\}', '', markdown)
    markdown = re.sub(r'<span[^>]*>(.*?)</span>', r'\1', markdown, flags=re.DOTALL)

    # <callout color="..."> → 블록인용문
    markdown = _convert_html_callouts(markdown)

    # video/audio 블록 → 마크다운 임베드
    markdown = re.sub(
        r'<video\s+src="([^"]+)"\s*(?:/>|></video>)',
        lambda m: f"![]({m.group(1)})",
        markdown,
    )
    markdown = re.sub(
        r'<audio\s+src="([^"]+)"\s*(?:/>|></audio>)',
        lambda m: f"![]({m.group(1)})",
        markdown,
    )

    # columns 블록 → 수평 구분선으로 순차 배치
    markdown = _convert_columns(markdown)

    # bookmark / file / pdf 블록 → 마크다운 링크
    markdown = _convert_linked_blocks(markdown)

    # HTML 테이블 → 마크다운 파이프 테이블
    markdown = _convert_html_tables(markdown)

    # toggle 처리 (<details><summary>)
    if expand_toggles:
        markdown = _expand_toggles(markdown)

    lines = markdown.split("\n")
    result: list[str] = []
    in_callout = False
    callout_emoji = "💡"

    for line in lines:
        # callout 펜스 시작
        if re.match(r'^:::\s*callout', line):
            in_callout = True
            m = re.search(r'icon="([^"]*)"', line)
            callout_emoji = m.group(1) if m else "💡"
            continue

        # callout 펜스 끝
        if line.startswith(":::") and in_callout:
            in_callout = False
            continue

        if in_callout:
            result.append(f"> {callout_emoji} {line}" if line.strip() else "")
            continue

        result.append(line)

    output = "\n".join(result)
    output = _apply_obsidian_link_conversion(output, link_context=link_context, reference_ids=reference_ids)

    return output.strip()


def _convert_columns(markdown: str) -> str:
    def columns_to_md(match: re.Match) -> str:
        body = match.group(1)
        cols = re.findall(r'<column>(.*?)</column>', body, re.DOTALL)
        parts = [col.strip() for col in cols if col.strip()]
        return "\n\n---\n\n".join(parts)

    return re.sub(r'<columns>(.*?)</columns>', columns_to_md, markdown, flags=re.DOTALL)


def _convert_linked_blocks(markdown: str) -> str:
    def bookmark_to_md(match: re.Match) -> str:
        tag = match.group(0)
        url_m = re.search(r'url="([^"]*)"', tag)
        title_m = re.search(r'title="([^"]*)"', tag)
        url = url_m.group(1) if url_m else ""
        title = title_m.group(1) if title_m else url
        return f"[{title or url}]({url})" if url else ""

    def file_to_md(match: re.Match) -> str:
        tag = match.group(0)
        url_m = re.search(r'url="([^"]*)"', tag)
        name_m = re.search(r'name="([^"]*)"', tag)
        url = url_m.group(1) if url_m else ""
        name = name_m.group(1) if name_m else url
        return f"[{name or url}]({url})" if url else ""

    def pdf_to_md(match: re.Match) -> str:
        tag = match.group(0)
        url_m = re.search(r'url="([^"]*)"', tag)
        url = url_m.group(1) if url_m else ""
        return f"[PDF]({url})" if url else ""

    markdown = re.sub(r'<bookmark\s[^>]*/>', bookmark_to_md, markdown)
    markdown = re.sub(r'<file\s[^>]*/>', file_to_md, markdown)
    markdown = re.sub(r'<pdf\s[^>]*/>', pdf_to_md, markdown)
    return markdown


def _convert_html_callouts(markdown: str) -> str:
    def callout_to_blockquote(match: re.Match) -> str:
        body = match.group(1)
        lines = body.split('\n')
        result = []
        for line in lines:
            stripped = line.strip()
            result.append(f"> {stripped}" if stripped else ">")
        while result and result[0] == ">":
            result.pop(0)
        while result and result[-1] == ">":
            result.pop()
        return "\n".join(result)

    return re.sub(r'<callout[^>]*>(.*?)</callout>', callout_to_blockquote, markdown, flags=re.DOTALL)


def _convert_html_tables(markdown: str) -> str:
    def table_to_md(match: re.Match) -> str:
        table_html = match.group(0)
        has_header = 'header-row="true"' in table_html

        rows = re.findall(r'<tr>(.*?)</tr>', table_html, re.DOTALL)
        if not rows:
            return table_html

        md_rows = []
        for row_html in rows:
            cells = re.findall(r'<t[dh][^>]*>(.*?)</t[dh]>', row_html, re.DOTALL)
            cells = [c.strip().replace('\n', ' ').replace('|', r'\|') for c in cells]
            if cells:
                md_rows.append(cells)

        if not md_rows:
            return table_html

        col_count = max(len(row) for row in md_rows)
        lines = []
        for i, row in enumerate(md_rows):
            while len(row) < col_count:
                row.append("")
            lines.append("| " + " | ".join(row) + " |")
            if i == 0 and has_header:
                lines.append("| " + " | ".join(["---"] * col_count) + " |")

        return "\n".join(lines)

    return re.sub(r'<table[^>]*>.*?</table>', table_to_md, markdown, flags=re.DOTALL)


def _expand_toggles(markdown: str) -> str:
    """<details><summary>제목</summary>내용</details> → ## 제목\n내용"""
    def replace_toggle(m: re.Match) -> str:
        title = m.group(1).strip()
        body = m.group(2).strip()
        return f"\n## {title}\n\n{body}\n"

    return re.sub(
        r'<details>\s*<summary>(.*?)</summary>(.*?)</details>',
        replace_toggle,
        markdown,
        flags=re.DOTALL,
    )


def _apply_obsidian_link_conversion(
    markdown: str,
    link_context: LinkContext | None = None,
    reference_ids: set[str] | None = None,
) -> str:
    """Convert Notion page mention tags in markdown text to Obsidian wikilinks."""
    def replace_link_with_text(match: re.Match) -> str:
        page_id = match.group(1)
        link_text = match.group(2)
        if reference_ids is not None:
            reference_ids.add(page_id)
        result = resolve_obsidian_page_link(link_text, page_id, link_context)
        return result if result is not None else match.group(0)

    def replace_mention_page_url(match: re.Match) -> str:
        url = match.group(1)
        page_id = extract_notion_page_id(url)
        if not page_id:
            return match.group(0)
        if reference_ids is not None:
            reference_ids.add(page_id)
        result = resolve_obsidian_page_link("", page_id, link_context)
        return result if result is not None else match.group(0)

    markdown = re.sub(
        r'<mention type="page" id="([^"]+)">([^<]+)</mention>',
        replace_link_with_text,
        markdown,
    )
    markdown = re.sub(
        r'<mention-page url="([^"]+)"\s*/>',
        replace_mention_page_url,
        markdown,
    )
    # user / date / database mention → 텍스트만 추출
    markdown = re.sub(
        r'<mention\s+type="(?!page)[^"]*"[^>]*>([^<]+)</mention>',
        r'\1',
        markdown,
    )
    return markdown
