from __future__ import annotations

import re
from pathlib import Path

from notion_mirror.models import LinkContext, MirrorPaths, StatePageMap
from notion_mirror.obsidian_format import format_obsidian_wikilink

NOTION_URL_MARKER = "notion.so/"
NOTION_PAGE_ID_RE = re.compile(r"([0-9a-fA-F]{32})")
FRONTMATTER_NOTION_URL_RE = re.compile(
    r"(^|\n)(source|notion_url):\s*(https://(?:www\.)?notion\.so/\S+)"
)
FRONTMATTER_NOTION_PAGE_ID_RE = re.compile(
    r"(^|\n)notion_page_id:\s*\"?([0-9a-fA-F-]{32,36})\"?"
)
MAX_FILENAME_SLUG_LENGTH = 80


def read_text_head(path: Path, max_chars: int) -> str:
    with path.open("r", encoding="utf-8") as handle:
        return handle.read(max_chars)


def normalize_notion_page_id(value: str) -> str | None:
    if not value:
        return None
    sanitized = value.replace("-", "")
    matches = NOTION_PAGE_ID_RE.findall(sanitized)
    if not matches:
        return None
    return matches[-1].lower()


def extract_notion_page_id(value: str) -> str | None:
    if not value or NOTION_URL_MARKER not in value:
        return None
    return normalize_notion_page_id(value)


def get_page_id(page: dict) -> str:
    return normalize_notion_page_id(page.get("id", "")) or page.get("id", "")


def get_page_id_suffix(page_id: str) -> str:
    normalized = normalize_notion_page_id(page_id) or page_id.replace("-", "").lower()
    return (normalized[:8] or "unknown0").lower()


def normalize_reference_ids(values: list[str] | set[str] | tuple[str, ...]) -> list[str]:
    normalized: set[str] = set()
    for value in values:
        page_id = normalize_notion_page_id(value or "")
        if page_id:
            normalized.add(page_id)
    return sorted(normalized)


def extract_frontmatter_page_id(head: str) -> str | None:
    if not head:
        return None
    page_id_match = FRONTMATTER_NOTION_PAGE_ID_RE.search(head)
    if page_id_match:
        return normalize_notion_page_id(page_id_match.group(2))
    url_match = FRONTMATTER_NOTION_URL_RE.search(head)
    if url_match:
        return extract_notion_page_id(url_match.group(3))
    return None


def to_slug(title: str, max_len: int = MAX_FILENAME_SLUG_LENGTH) -> str:
    slug = re.sub(r"[^\w\sㄱ-ㅎㅏ-ㅣ가-힣-]", "", title)
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = re.sub(r"-+", "-", slug)
    return slug.strip("-")[:max_len].rstrip("-") or "untitled"


def to_vault_link_target(vault: Path, path: Path) -> str:
    return path.relative_to(vault).with_suffix("").as_posix()


def unique_target(targets: list[str]) -> str | None:
    if len(targets) == 1:
        return targets[0]
    return None


def build_local_link_index(
    paths: MirrorPaths,
    *,
    allow_full_scan: bool = False,
) -> tuple[dict[str, str], dict[str, list[str]]]:
    local_by_page_id: dict[str, str] = {}
    notes_by_slug: dict[str, set[str]] = {}
    notes_root = paths.vault / "notes"

    if notes_root.exists():
        for path in notes_root.rglob("*.md"):
            if not path.is_file():
                continue
            notes_by_slug.setdefault(to_slug(path.stem), set()).add(
                to_vault_link_target(paths.vault, path)
            )

    if allow_full_scan:
        for path in paths.vault.rglob("*.md"):
            if ".obsidian" in path.parts or not path.is_file():
                continue
            try:
                head = read_text_head(path, 4096)
            except Exception:
                continue
            page_id = extract_frontmatter_page_id(head)
            if page_id and page_id not in local_by_page_id:
                local_by_page_id[page_id] = to_vault_link_target(paths.vault, path)

    return (
        local_by_page_id,
        {slug: sorted(targets) for slug, targets in notes_by_slug.items()},
    )


def build_future_link_index(managed_pages: dict[str, StatePageMap]) -> dict[str, str]:
    future_by_page_id: dict[str, str] = {}
    for pages in managed_pages.values():
        for page_id, entry in pages.items():
            path = entry.get("path", "")
            if page_id and path:
                future_by_page_id[page_id] = (
                    Path("mirror") / Path(str(path))
                ).with_suffix("").as_posix()
    return future_by_page_id


def build_link_context(
    paths: MirrorPaths,
    managed_pages: dict[str, StatePageMap],
    *,
    allow_full_scan: bool = False,
) -> LinkContext:
    local_by_page_id, notes_by_slug = build_local_link_index(
        paths,
        allow_full_scan=allow_full_scan,
    )
    return LinkContext(
        local_by_page_id=local_by_page_id,
        notes_by_slug=notes_by_slug,
        future_by_page_id=build_future_link_index(managed_pages),
    )


def _alias_from_target(target: str) -> str:
    """Derive a human-readable alias from a vault link target path."""
    stem = Path(target).name
    stem = re.sub(r"-{1,2}[0-9a-f]{8}$", "", stem)
    return stem.replace("-", " ").strip()


def resolve_obsidian_page_link(
    text: str,
    page_id: str,
    link_context: LinkContext | None = None,
) -> str | None:
    if not page_id or link_context is None:
        return None

    target = link_context.future_by_page_id.get(page_id)
    if not target:
        target = link_context.local_by_page_id.get(page_id)
    if not target and text:
        target = unique_target(link_context.notes_by_slug.get(to_slug(text), []))
    if not target:
        return None

    alias = text if text else _alias_from_target(target)
    return format_obsidian_wikilink(target, alias)
