from __future__ import annotations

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


def block_to_md(
    block: dict,
    *,
    depth: int = 0,
    link_context: LinkContext | None = None,
    expand_toggles: bool = False,
    reference_ids: set[str] | None = None,
) -> str:
    block_type = block.get("type", "")
    indent = "  " * depth
    data = block.get(block_type, {})

    if block_type == "paragraph":
        text = rich_text_to_md(
            data.get("rich_text", []),
            link_context=link_context,
            reference_ids=reference_ids,
        )
        return f"{indent}{text}\n" if text.strip() else "\n"
    if block_type in ("heading_1", "heading_2", "heading_3"):
        level = int(block_type[-1])
        return (
            f"\n{'#' * level} "
            f"{rich_text_to_md(data.get('rich_text', []), link_context=link_context, reference_ids=reference_ids)}\n\n"
        )
    if block_type == "bulleted_list_item":
        return (
            f"{indent}- "
            f"{rich_text_to_md(data.get('rich_text', []), link_context=link_context, reference_ids=reference_ids)}\n"
        )
    if block_type == "numbered_list_item":
        return (
            f"{indent}1. "
            f"{rich_text_to_md(data.get('rich_text', []), link_context=link_context, reference_ids=reference_ids)}\n"
        )
    if block_type == "to_do":
        checked = "x" if data.get("checked") else " "
        return (
            f"{indent}- [{checked}] "
            f"{rich_text_to_md(data.get('rich_text', []), link_context=link_context, reference_ids=reference_ids)}\n"
        )
    if block_type == "quote":
        return (
            f"{indent}> "
            f"{rich_text_to_md(data.get('rich_text', []), link_context=link_context, reference_ids=reference_ids)}\n"
        )
    if block_type == "callout":
        icon = data.get("icon") or {}
        emoji = icon.get("emoji", "💡") if icon.get("type") == "emoji" else "💡"
        return (
            f"{indent}> {emoji} "
            f"{rich_text_to_md(data.get('rich_text', []), link_context=link_context, reference_ids=reference_ids)}\n"
        )
    if block_type == "code":
        language = data.get("language", "")
        return (
            f"```{language}\n"
            f"{rich_text_to_md(data.get('rich_text', []), link_context=link_context, reference_ids=reference_ids)}\n"
            "```\n"
        )
    if block_type == "divider":
        return "---\n"
    if block_type == "image":
        url = data.get("external", {}).get("url") or data.get("file", {}).get("url", "")
        caption = rich_text_to_md(
            data.get("caption", []),
            link_context=link_context,
            reference_ids=reference_ids,
        )
        return f"![{caption}]({url})\n"
    if block_type == "toggle":
        text = rich_text_to_md(
            data.get("rich_text", []),
            link_context=link_context,
            reference_ids=reference_ids,
        )
        if expand_toggles:
            heading_level = min(depth + 3, 6)
            return f"\n{'#' * heading_level} {text}\n\n" if text.strip() else ""
        return f"{indent}<details><summary>{text}</summary>\n"
    return ""


def blocks_to_markdown(
    blocks: list[dict],
    context: RenderContext,
    *,
    depth: int = 0,
    expand_toggles: bool = False,
    reference_ids: set[str] | None = None,
) -> str:
    lines: list[str] = []
    for block in blocks:
        try:
            markdown = block_to_md(
                block,
                depth=depth,
                link_context=context.link_context,
                expand_toggles=expand_toggles,
                reference_ids=reference_ids,
            )
        except Exception as exc:
            print(
                messages.BLOCK_RENDER_ERROR.format(
                    block_type=block.get("type", "unknown"),
                    block_id=block.get("id", ""),
                    error=exc,
                ),
                file=sys.stderr,
            )
            markdown = ""
        if markdown:
            lines.append(markdown)
        if block.get("has_children"):
            try:
                children = context.block_children_provider(block["id"])
                if expand_toggles and block.get("type") == "toggle":
                    child_depth = 0
                else:
                    child_depth = depth + 1
                child_markdown = blocks_to_markdown(
                    children,
                    context,
                    depth=child_depth,
                    expand_toggles=expand_toggles,
                    reference_ids=reference_ids,
                )
                if child_markdown:
                    lines.append(child_markdown)
                    if block.get("type") == "toggle" and not expand_toggles:
                        lines.append("</details>\n")
            except Exception as exc:
                lines.append(messages.CHILD_BLOCK_ERROR.format(error=exc))
    return "".join(lines)


def render_page_body(
    page: Page,
    context: RenderContext,
    *,
    suppress_errors: bool = False,
    expand_toggles: bool = False,
    reference_ids: set[str] | None = None,
) -> str:
    try:
        return blocks_to_markdown(
            context.block_children_provider(page["id"]),
            context,
            expand_toggles=expand_toggles,
            reference_ids=reference_ids,
        ).strip()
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
