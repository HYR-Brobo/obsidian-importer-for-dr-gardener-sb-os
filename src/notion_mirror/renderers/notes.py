from __future__ import annotations

from notion_mirror.link_index import get_page_id
from notion_mirror.markdown_renderer import render_page_body
from notion_mirror.models import RenderContext, RenderedPage
from notion_mirror.renderers.common import AREA_RELATION_PROPERTIES, BOOK_RELATION_PROPERTIES, RELATED_NOTE_RELATION_PROPERTIES
from notion_mirror.renderers.common import DAILY_RELATION_PROPERTIES, TASK_RELATION_PROPERTIES, finalize_rendered_page, fmt_list
from notion_mirror.renderers.common import get_checkbox, get_url
from notion_mirror.renderers.common import get_select, get_status, get_title, resolve_page_relations
from notion_mirror.writer import build_filename, build_frontmatter


def render_note(page: dict, context: RenderContext) -> RenderedPage:
    props = page["properties"]
    title = get_title(page)
    note_status = get_status(props, "노트 상태")
    category = get_select(props, "분류")
    created = (props.get("생성 일시") or {}).get("created_time", "")[:10]
    pinned = get_checkbox(props, "고정하기")
    url = get_url(props)
    url_line = f"\n**URL:** {url}\n" if url else ""
    pinned_mark = " | **고정**" if pinned else ""
    reference_ids: set[str] = set()
    areas = resolve_page_relations(page, AREA_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    projects = resolve_page_relations(page, "프로젝트", context, reference_ids=reference_ids)
    tasks = resolve_page_relations(page, TASK_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    related_notes = resolve_page_relations(page, RELATED_NOTE_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    books = resolve_page_relations(page, BOOK_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    daily = resolve_page_relations(page, DAILY_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    body = render_page_body(
        page,
        context,
        expand_toggles=note_status.strip() in ("스택 노트", "구조 노트"),
        reference_ids=reference_ids,
    )
    frontmatter = build_frontmatter(
        page,
        title,
        [
            ("type", "note"),
            ("note_status", note_status),
            ("category", category),
            ("created", created),
            ("pinned", pinned),
            ("url", url),
        ],
    )
    content = f"""{frontmatter}

# {title}

**상태:** {note_status} | **분류:** {category} | **생성:** {created}{pinned_mark}
{url_line}
## 영역·자원

{fmt_list(areas)}

## 프로젝트

{fmt_list(projects)}

## 연결된 할일

{fmt_list(tasks)}

## 연결된 노트

{fmt_list(related_notes)}

## 연결된 책

{fmt_list(books)}

## 일별 요약

{fmt_list(daily)}
"""
    if body:
        content += f"\n## 내용\n\n{body}\n"
    return finalize_rendered_page(
        build_filename(title, get_page_id(page)),
        content,
        reference_ids,
    )
