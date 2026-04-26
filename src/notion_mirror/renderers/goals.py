from __future__ import annotations

from notion_mirror.link_index import get_page_id
from notion_mirror.models import RenderContext, RenderedPage
from notion_mirror.renderers.common import AREA_RELATION_PROPERTIES, finalize_rendered_page, fmt_list
from notion_mirror.renderers.common import get_date, get_select, get_status, get_title, resolve_page_relations
from notion_mirror.writer import build_filename, build_frontmatter


def render_goal(page: dict, context: RenderContext) -> RenderedPage:
    props = page["properties"]
    title = get_title(page)
    status = get_status(props)
    year = get_select(props, "연간 목표")
    quarter = get_select(props, "분기 목표")
    start = get_date(props, "시작일")
    end = get_date(props, "종료일")
    reference_ids: set[str] = set()
    areas = resolve_page_relations(page, AREA_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    projects = resolve_page_relations(page, "프로젝트", context, reference_ids=reference_ids)
    frontmatter = build_frontmatter(
        page,
        title,
        [
            ("type", "goal"),
            ("status", status),
            ("year", year),
            ("quarter", quarter),
            ("start", start),
            ("end", end),
        ],
    )
    content = f"""{frontmatter}

# {title}

| | |
|---|---|
| 상태 | {status} |
| 기간 | {year} {quarter} |
| 시작 | {start} |
| 종료 | {end} |

## 영역·자원

{fmt_list(areas)}

## 프로젝트

{fmt_list(projects)}
"""
    return finalize_rendered_page(
        build_filename(title, get_page_id(page)),
        content,
        reference_ids,
    )
