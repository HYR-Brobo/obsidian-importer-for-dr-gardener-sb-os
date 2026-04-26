from __future__ import annotations

from notion_mirror.link_index import get_page_id
from notion_mirror.models import RenderContext, RenderedPage
from notion_mirror.renderers.common import NOTE_RELATION_PROPERTIES
from notion_mirror.renderers.common import finalize_rendered_page, fmt_list, get_status, get_title, resolve_page_relations
from notion_mirror.writer import build_filename, build_frontmatter


def render_area(page: dict, context: RenderContext) -> RenderedPage:
    props = page["properties"]
    title = get_title(page)
    status = get_status(props)
    reference_ids: set[str] = set()
    goals = resolve_page_relations(page, "목표", context, reference_ids=reference_ids)
    projects = resolve_page_relations(page, "프로젝트", context, reference_ids=reference_ids)
    notes = resolve_page_relations(page, NOTE_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    frontmatter = build_frontmatter(
        page,
        title,
        [
            ("type", "area"),
            ("status", status),
        ],
    )
    content = f"""{frontmatter}

# {title}

**상태:** {status}

## 목표

{fmt_list(goals)}

## 프로젝트

{fmt_list(projects)}

## 노트

{fmt_list(notes)}
"""
    return finalize_rendered_page(
        build_filename(title, get_page_id(page)),
        content,
        reference_ids,
    )
