from __future__ import annotations

from notion_mirror.link_index import get_page_id
from notion_mirror.markdown_renderer import render_page_body
from notion_mirror.models import RenderContext, RenderedPage
from notion_mirror.renderers.common import DAILY_RELATION_PROPERTIES, RELATED_NOTE_RELATION_PROPERTIES
from notion_mirror.renderers.common import finalize_rendered_page, fmt_list, get_date, get_multi_select, get_number
from notion_mirror.renderers.common import get_rich_text, get_select, get_status, get_title, resolve_page_relations
from notion_mirror.writer import build_filename, build_frontmatter


def render_book(page: dict, context: RenderContext) -> RenderedPage:
    props = page["properties"]
    title = get_title(page)
    status = get_status(props)
    structure_status = get_status(props, "구조화 상태")
    author = get_rich_text(props, "저자")
    one_line = get_rich_text(props, "한 줄 평")
    rating = get_select(props, "평점")
    collections = get_multi_select(props, "컬렉션")
    found_at = get_rich_text(props, "알게 된 곳")
    total_pages = get_number(props, "전체 페이지")
    read_pages = get_number(props, "읽은 페이지")
    started = get_date(props, "시작한 날")
    finished = get_date(props, "완독한 날")
    stopped = get_date(props, "중단한 날")
    reference_ids: set[str] = set()
    related_notes = resolve_page_relations(page, RELATED_NOTE_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    daily = resolve_page_relations(page, DAILY_RELATION_PROPERTIES, context, reference_ids=reference_ids)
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
            ("structure_status", structure_status),
            ("author", author),
            ("rating", rating),
            ("collections", collections),
            ("one_line_review", one_line),
            ("found_at", found_at),
            ("total_pages", "" if total_pages is None else total_pages),
            ("read_pages", "" if read_pages is None else read_pages),
            ("started", started),
            ("finished", finished),
            ("stopped", stopped),
        ],
    )
    pages_text = f"{read_pages or 0} / {total_pages}" if total_pages else ""
    content = f"""{frontmatter}

# {title}

| | |
|---|---|
| 상태 | {status} |
| 구조화 상태 | {structure_status} |
| 저자 | {author} |
| 평점 | {rating} |
| 컬렉션 | {", ".join(collections)} |
| 한 줄 평 | {one_line} |
| 알게 된 곳 | {found_at} |
| 페이지 | {pages_text} |
| 시작한 날 | {started} |
| 완독한 날 | {finished} |
| 중단한 날 | {stopped} |

## 연결된 노트

{fmt_list(related_notes)}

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
