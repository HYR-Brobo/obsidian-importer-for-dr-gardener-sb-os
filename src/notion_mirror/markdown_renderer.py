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
    return markdown
