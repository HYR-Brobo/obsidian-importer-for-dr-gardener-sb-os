from __future__ import annotations

from notion_mirror.link_index import get_page_id
from notion_mirror.markdown_renderer import render_page_body
from notion_mirror.models import RenderContext, RenderedPage
from notion_mirror.renderers.common import RELATED_NOTE_RELATION_PROPERTIES, finalize_rendered_page, fmt_list
from notion_mirror.renderers.common import ROUTINE_RELATION_PROPERTIES, get_checkbox, get_created, get_date, get_select
from notion_mirror.renderers.common import get_title, get_url, resolve_page_relations
from notion_mirror.writer import build_filename, build_frontmatter


def render_task(page: dict, context: RenderContext) -> RenderedPage:
    props = page["properties"]
    title = get_title(page)
    done = (props.get("완료") or {}).get("checkbox", False)
    date = get_date(props, "날짜")
    clarify = get_select(props, "명료화")
    contexts = [option["name"] for option in (props.get("다음 행동 상황") or {}).get("multi_select", [])]
    highlight = get_checkbox(props, "오늘의 하이라이트")
    url = get_url(props)
    created = get_created(props)
    highlight_mark = "⭐" if highlight else ""
    reference_ids: set[str] = set()
    projects = resolve_page_relations(page, "프로젝트", context, reference_ids=reference_ids)
    notes = resolve_page_relations(page, RELATED_NOTE_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    routines = resolve_page_relations(page, ROUTINE_RELATION_PROPERTIES, context, reference_ids=reference_ids)
    body = render_page_body(page, context, reference_ids=reference_ids)
    display_title = f"~~{title}~~" if done else title
    filename = build_filename(title, get_page_id(page), date)
    frontmatter = build_frontmatter(
        page,
        title,
        [
            ("type", "task"),
            ("done", done),
            ("date", date),
            ("clarify", clarify),
            ("contexts", contexts),
            ("highlight", highlight),
            ("url", url),
            ("created", created),
        ],
    )
    content = f"""{frontmatter}

# {display_title}

| | |
|---|---|
| 완료 | {"✅" if done else "⬜"} |
| 날짜 | {date} |
| 명료화 | {clarify} |
| 상황 | {", ".join(contexts)} |
| 오늘의 하이라이트 | {highlight_mark} |
| URL | {url} |

## 프로젝트

{fmt_list(projects)}

## 연결된 노트

{fmt_list(notes)}

## 루틴

{fmt_list(routines)}
"""
    if body:
        content += f"\n## 내용\n\n{body}\n"
    return finalize_rendered_page(filename, content, reference_ids)
