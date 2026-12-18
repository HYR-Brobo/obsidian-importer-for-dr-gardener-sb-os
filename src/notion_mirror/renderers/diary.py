from __future__ import annotations

from notion_mirror.link_index import get_page_id
from notion_mirror.markdown_renderer import render_page_body, rich_text_to_md
from notion_mirror.models import RenderContext, RenderedPage
from notion_mirror.renderers.common import finalize_rendered_page, fmt_list, get_date
from notion_mirror.renderers.common import resolve_page_relations, resolve_relation_titles
from notion_mirror.writer import build_filename, build_frontmatter


def render_diary(page: dict, context: RenderContext) -> RenderedPage:
    props = page["properties"]
    title_rt = props.get("제목", {}).get("title", [])
    title = rich_text_to_md(title_rt) if title_rt else "(제목 없음)"
    date = get_date(props, "날짜")
    highlight_rt = props.get("오늘의 하이라이트", {}).get("rich_text", [])
    highlight = rich_text_to_md(highlight_rt) if highlight_rt else ""
    favorite = props.get("즐겨찾기", {}).get("checkbox", False)
    reference_ids: set[str] = set()
    diarybooks = resolve_page_relations(page, "일기장", context, reference_ids=reference_ids)
    moods = resolve_relation_titles(page, "기분", context)
    mood_body = f"\n**기분:** {', '.join(moods)}\n" if moods else ""
    body = render_page_body(page, context, reference_ids=reference_ids)
    filename = build_filename(title, get_page_id(page), date)
    highlight_body = f"\n**하이라이트:** {highlight}\n" if highlight else ""
    frontmatter = build_frontmatter(
        page,
        title,
        [
            ("type", "diary"),
            ("date", date),
            ("highlight", highlight),
            ("favorite", favorite),
            ("mood", moods),
            ("tags", ["일기"]),
        ],
    )
    content = f"""{frontmatter}

# {title}

**날짜:** {date}{highlight_body}{mood_body}

## 일기장

{fmt_list(diarybooks)}

{body}
"""
    return finalize_rendered_page(filename, content, reference_ids)
