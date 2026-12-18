from __future__ import annotations

from notion_mirror.link_index import get_page_id, normalize_notion_page_id, normalize_reference_ids
from notion_mirror.markdown_renderer import rich_text_to_md
from notion_mirror.models import PropertyNames, RelationLookup, RenderContext, RenderedPage
from notion_mirror.obsidian_format import format_obsidian_wikilink

AREA_RELATION_PROPERTIES = ("영역 · 자원", "영역·자원")
TASK_RELATION_PROPERTIES = ("할 일", "할일")
NOTE_RELATION_PROPERTIES = ("노트",)
RELATED_NOTE_RELATION_PROPERTIES = ("연결된 노트", "노트")
BOOK_RELATION_PROPERTIES = ("연결된 책", "책")
ROUTINE_RELATION_PROPERTIES = ("루틴",)
DAILY_RELATION_PROPERTIES = ("일별 요약",)


def iter_property_names(prop_names: PropertyNames) -> list[str]:
    if isinstance(prop_names, str):
        return [prop_names]
    return [name for name in prop_names if name]


def get_title(page: dict) -> str:
    for key in ["제목", "이름"]:
        prop = page["properties"].get(key, {})
        if prop.get("title"):
            return rich_text_to_md(prop["title"])
    return "(제목 없음)"


def get_status(props: dict, key: str = "상태") -> str:
    return ((props.get(key) or {}).get("status") or {}).get("name", "")


def get_select(props: dict, key: str) -> str:
    return ((props.get(key) or {}).get("select") or {}).get("name", "")


def get_date(props: dict, key: str) -> str:
    value = ((props.get(key) or {}).get("date") or {}).get("start", "")
    return value[:10] if value else ""


def get_checkbox(props: dict, key: str) -> bool:
    return bool((props.get(key) or {}).get("checkbox", False))


def get_url(props: dict, key: str = "URL") -> str:
    return (props.get(key) or {}).get("url") or ""


def get_number(props: dict, key: str):
    return (props.get(key) or {}).get("number")


def get_multi_select(props: dict, key: str) -> list[str]:
    return [option["name"] for option in (props.get(key) or {}).get("multi_select", []) if option.get("name")]


def get_rich_text(props: dict, key: str) -> str:
    rich_text = (props.get(key) or {}).get("rich_text") or []
    return rich_text_to_md(rich_text) if rich_text else ""


def get_created(props: dict, key: str = "생성 일시") -> str:
    return ((props.get(key) or {}).get("created_time") or "")[:10]


def resolve_relation_titles(page: dict, prop_names: PropertyNames, context: RenderContext) -> list[str]:
    """Titles of related pages that are not mirrored (e.g. Mood)."""
    provider = getattr(context, "page_title_provider", None)
    titles: list[str] = []
    for relation in get_page_relations(page, prop_names, context):
        relation_id = normalize_notion_page_id(relation.get("id", "")) or relation.get("id", "")
        info = context.lookup.get(relation_id)
        title = info["title"] if info else (provider(relation_id) if provider and relation_id else "")
        if title:
            titles.append(title)
    return titles


def fmt_list(links: list[str]) -> str:
    return "\n".join(f"- {link}" for link in links) if links else "_없음_"


def resolve_relations(
    relation_list: list[dict],
    lookup: RelationLookup,
    reference_ids: set[str] | None = None,
) -> list[str]:
    links: list[str] = []
    for relation in relation_list:
        relation_id = normalize_notion_page_id(relation.get("id", "")) or relation.get("id", "")
        if relation_id and reference_ids is not None:
            reference_ids.add(relation_id)
        info = lookup.get(relation_id)
        if info:
            links.append(format_obsidian_wikilink(info["target"], info["title"]))
    return links


def get_page_relations(
    page: dict,
    prop_names: PropertyNames,
    context: RenderContext,
) -> list[dict]:
    props = page.get("properties") or {}
    for prop_name in iter_property_names(prop_names):
        prop = props.get(prop_name) or {}
        relation_list = prop.get("relation", [])

        if prop.get("type") != "relation":
            continue

        if not prop.get("has_more"):
            return relation_list

        page_id = get_page_id(page)
        property_id = prop.get("id", "")
        if not page_id or not property_id:
            return relation_list

        try:
            full_relations = context.relation_property_provider(page_id, property_id)
        except Exception:
            return relation_list

        return full_relations or relation_list

    return []


def resolve_page_relations(
    page: dict,
    prop_names: PropertyNames,
    context: RenderContext,
    reference_ids: set[str] | None = None,
) -> list[str]:
    return resolve_relations(
        get_page_relations(page, prop_names, context),
        context.lookup,
        reference_ids=reference_ids,
    )


def finalize_rendered_page(
    filename: str,
    content: str,
    reference_ids: set[str] | None,
) -> RenderedPage:
    return RenderedPage(
        filename=filename,
        content=content,
        outgoing_refs=tuple(normalize_reference_ids(reference_ids or [])),
    )
