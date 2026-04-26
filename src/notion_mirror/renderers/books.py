from __future__ import annotations

from notion_mirror.link_index import get_page_id
from notion_mirror.markdown_renderer import render_page_body
from notion_mirror.models import RenderContext, RenderedPage
from notion_mirror.renderers.common import RELATED_NOTE_RELATION_PROPERTIES, finalize_rendered_page, fmt_list
from notion_mirror.renderers.common import get_status, get_title, resolve_page_relations
from notion_mirror.writer import build_filename, build_frontmatter


def render_book(page: dict, context: RenderContext) -> RenderedPage:
    props = page["properties"]
    title = get_title(page)
    status = get_status(props)
    reference_ids: set[str] = set()
    related_notes = resolve_page_relations(page, RELATED_NOTE_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    body = render_page_body(
        page,
        context,
        expand_toggles=True,
        reference_ids=reference_ids,
    )
    frontmatter = build_frontmatter(
        page,
        title,
        [
            ("type", "book"),
            ("status", status),
        ],
    )
    content = f"""{frontmatter}

# {title}

**상태:** {status}

## 연결된 노트

{fmt_list(related_notes)}
"""
    if body:
        content += f"\n## 내용\n\n{body}\n"
    return finalize_rendered_page(
        build_filename(title, get_page_id(page)),
        content,
        reference_ids,
    )
