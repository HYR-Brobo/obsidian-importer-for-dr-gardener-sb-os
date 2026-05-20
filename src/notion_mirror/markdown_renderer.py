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
        if context.markdown_provider is not None:
            enhanced_md = context.markdown_provider(page["id"])
            return enhanced_markdown_to_obsidian(
                enhanced_md,
                link_context=context.link_context,
                reference_ids=reference_ids,
            )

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


def enhanced_markdown_to_obsidian(
    markdown: str,
    link_context: LinkContext | None = None,
    reference_ids: set[str] | None = None,
) -> str:
    """Convert Enhanced Markdown (Notion-flavored) to Obsidian-compatible markdown.

    Handles:
    - Callout blocks (::: callout -> > emoji)
    - Columns (<columns> tags -> plain text)
    - Toggles (<details> tags -> keep as-is or expand)
    - Empty blocks (<empty-block/> -> blank lines)
    - Unknown tags (<unknown> -> removed)
    - Internal Notion links -> Obsidian links
    """
    import re

    markdown = re.sub(r'<empty-block\s*/?>', '\n', markdown)
    markdown = re.sub(r'<unknown[^>]*/?>', '', markdown)

    lines = markdown.split("\n")
    result: list[str] = []
    in_columns = False
    in_callout = False
    callout_emoji = "💡"

    for line in lines:
        if line.startswith(":::")  and "callout" in line:
            in_callout = True
            match = re.search(r'icon="([^"]*)"', line)
            callout_emoji = match.group(1) if match else "💡"
            continue

        if line.startswith(":::") and in_callout:
            in_callout = False
            continue

        if "<columns>" in line or "<column>" in line:
            in_columns = True
            continue

        if "</columns>" in line or "</column>" in line:
            in_columns = False
            continue

        if line.startswith("<details>") or line.startswith("<summary>"):
            result.append(line)
            continue

        if "</details>" in line or "</summary>" in line:
            result.append(line)
            continue

        if in_callout:
            if line.strip():
                result.append(f"> {callout_emoji} {line}")
            else:
                result.append("")
            continue

        if in_columns:
            if line.strip():
                result.append(line)
            continue

        result.append(line)

    output = "\n".join(result)

    output = _apply_obsidian_link_conversion(
        output,
        link_context=link_context,
        reference_ids=reference_ids,
    )

    return output.strip()


def _apply_obsidian_link_conversion(
    markdown: str,
    link_context: LinkContext | None = None,
    reference_ids: set[str] | None = None,
) -> str:
    """Convert Notion page mentions/links in markdown to Obsidian links."""
    import re
    from notion_mirror.link_index import extract_notion_page_id

    def replace_link_with_text(match):
        page_id = match.group(1)
        link_text = match.group(2)

        if reference_ids is not None:
            reference_ids.add(page_id)

        obsidian_link = resolve_obsidian_page_link(link_text, page_id, link_context)
        if obsidian_link is not None:
            return obsidian_link

        return match.group(0)

    def replace_mention_page_url(match):
        url = match.group(1)
        page_id = extract_notion_page_id(url)
        if not page_id:
            return match.group(0)

        if reference_ids is not None:
            reference_ids.add(page_id)

        obsidian_link = resolve_obsidian_page_link("", page_id, link_context)
        if obsidian_link is not None:
            return obsidian_link

        return match.group(0)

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
