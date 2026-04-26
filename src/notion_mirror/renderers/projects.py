from __future__ import annotations

from notion_mirror.link_index import get_page_id
from notion_mirror.markdown_renderer import render_page_body
from notion_mirror.models import RenderContext, RenderedPage
from notion_mirror.renderers.common import AREA_RELATION_PROPERTIES, NOTE_RELATION_PROPERTIES, TASK_RELATION_PROPERTIES
from notion_mirror.renderers.common import finalize_rendered_page, fmt_list, get_date, get_status, get_title, resolve_page_relations
from notion_mirror.writer import build_filename, build_frontmatter


def render_project(page: dict, context: RenderContext) -> RenderedPage:
    props = page["properties"]
    title = get_title(page)
    status = get_status(props)
    start = get_date(props, "시작일")
    end = get_date(props, "종료일")
    reference_ids: set[str] = set()
    areas = resolve_page_relations(page, AREA_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    goals = resolve_page_relations(page, "목표", context, reference_ids=reference_ids)
    tasks = resolve_page_relations(page, TASK_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    notes = resolve_page_relations(page, NOTE_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    body = render_page_body(page, context, reference_ids=reference_ids)
    frontmatter = build_frontmatter(
        page,
        title,
        [
            ("type", "project"),
            ("status", status),
            ("start", start),
            ("end", end),
        ],
    )
    content = f"""{frontmatter}

# {title}

| | |
|---|---|
| 상태 | {status} |
| 시작 | {start} |
| 종료 | {end} |

## 영역·자원

{fmt_list(areas)}

## 목표

{fmt_list(goals)}

## 할일

{fmt_list(tasks)}

## 노트

{fmt_list(notes)}
"""
    if body:
        content += f"\n## 메모\n\n{body}\n"
    return finalize_rendered_page(
        build_filename(title, get_page_id(page)),
        content,
        reference_ids,
    )
