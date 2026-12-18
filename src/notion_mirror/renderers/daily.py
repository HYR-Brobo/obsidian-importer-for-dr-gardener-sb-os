from __future__ import annotations

from notion_mirror.link_index import get_page_id
from notion_mirror.markdown_renderer import render_page_body
from notion_mirror.models import RenderContext, RenderedPage
from notion_mirror.renderers.common import NOTE_RELATION_PROPERTIES, finalize_rendered_page, fmt_list, get_date
from notion_mirror.renderers.common import get_title, resolve_page_relations
from notion_mirror.writer import build_filename, build_frontmatter

# 일별 요약 (더 스택룸): the day's notes and finished books.
# Rollup counts are derived from the lists below instead of copied, so they cannot go stale.


def render_daily(page: dict, context: RenderContext) -> RenderedPage:
    props = page["properties"]
    title = get_title(page)
    date = get_date(props, "날짜")
    reference_ids: set[str] = set()
    notes = resolve_page_relations(page, NOTE_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    books = resolve_page_relations(page, ("책",), context, reference_ids=reference_ids)
    body = render_page_body(page, context, reference_ids=reference_ids)
    frontmatter = build_frontmatter(
        page,
        title,
        [
            ("type", "daily_summary"),
            ("date", date),
            ("linked_notes", len(notes)),
            ("linked_books", len(books)),
        ],
    )
    content = f"""{frontmatter}

# {title}

**날짜:** {date}

## 노트

{fmt_list(notes)}

## 책

{fmt_list(books)}
"""
    if body:
        content += f"\n## 내용\n\n{body}\n"
    return finalize_rendered_page(
        build_filename(title, get_page_id(page), date),
        content,
        reference_ids,
    )
