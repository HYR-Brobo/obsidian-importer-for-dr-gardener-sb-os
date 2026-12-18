from __future__ import annotations

from notion_mirror.link_index import get_page_id
from notion_mirror.markdown_renderer import render_page_body
from notion_mirror.models import RenderContext, RenderedPage
from notion_mirror.renderers.common import AREA_RELATION_PROPERTIES, finalize_rendered_page, fmt_list, get_date
from notion_mirror.renderers.common import get_multi_select, get_number, get_select, get_status, get_title
from notion_mirror.renderers.common import resolve_page_relations
from notion_mirror.writer import build_filename, build_frontmatter

# Formula/rollup values (연속, 완료율, 다음 시행 날짜 ...) are left out on purpose:
# they change daily without bumping last_edited_time, so a mirror copy would go stale.


def render_routine(page: dict, context: RenderContext) -> RenderedPage:
    props = page["properties"]
    title = get_title(page)
    routine_type = get_status(props, "루틴 유형")
    status = get_status(props)
    interval = get_select(props, "반복 간격")
    frequency = get_number(props, "반복 빈도")
    weekdays = get_multi_select(props, "반복 요일")
    start = get_date(props, "반복 시작일")
    auto_create = get_status(props, "완료 시 자동 생성")
    reference_ids: set[str] = set()
    areas = resolve_page_relations(page, AREA_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    tasks = resolve_page_relations(page, "생성된 반복 할 일", context, reference_ids=reference_ids)
    body = render_page_body(page, context, reference_ids=reference_ids)
    frontmatter = build_frontmatter(
        page,
        title,
        [
            ("type", "routine"),
            ("routine_type", routine_type),
            ("status", status),
            ("interval", interval),
            ("frequency", "" if frequency is None else frequency),
            ("weekdays", weekdays),
            ("start", start),
            ("auto_create", auto_create),
        ],
    )
    content = f"""{frontmatter}

# {title}

| | |
|---|---|
| 루틴 유형 | {routine_type} |
| 상태 | {status} |
| 반복 간격 | {interval} |
| 반복 빈도 | {"" if frequency is None else frequency} |
| 반복 요일 | {", ".join(weekdays)} |
| 반복 시작일 | {start} |
| 완료 시 자동 생성 | {auto_create} |

## 영역·자원

{fmt_list(areas)}

## 생성된 반복 할 일

{fmt_list(tasks)}
"""
    if body:
        content += f"\n## 내용\n\n{body}\n"
    return finalize_rendered_page(
        build_filename(title, get_page_id(page)),
        content,
        reference_ids,
    )
