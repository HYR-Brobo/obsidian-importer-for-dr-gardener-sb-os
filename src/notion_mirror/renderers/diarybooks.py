from __future__ import annotations

from notion_mirror.link_index import get_page_id
from notion_mirror.models import RenderContext, RenderedPage
from notion_mirror.renderers.common import finalize_rendered_page, fmt_list, get_page_relations, get_title, resolve_page_relations
from notion_mirror.writer import build_filename, build_frontmatter


def render_diarybook(page: dict, context: RenderContext) -> RenderedPage:
    title = get_title(page)
    reference_ids: set[str] = set()
    diaries = resolve_page_relations(page, "일기", context, reference_ids=reference_ids)
    diary_count = len(get_page_relations(page, "일기", context))
    frontmatter = build_frontmatter(
        page,
        title,
        [
            ("type", "diarybook"),
            ("diary_count", diary_count),
        ],
    )
    content = f"""{frontmatter}

# {title}

**일기 개수:** {diary_count}

## 일기

{fmt_list(diaries)}
"""
    return finalize_rendered_page(
        build_filename(title, get_page_id(page)),
        content,
        reference_ids,
    )
