from __future__ import annotations

import json
import re
from pathlib import Path

from notion_mirror.link_index import get_page_id, get_page_id_suffix, to_slug
from notion_mirror.models import MirrorCounts, MirrorPaths, Page

NAMU_FOOTNOTE_LINK_RE = re.compile(
    r"\[\[([^\]\n]+)\]\]\((https://namu\.wiki/w/[^)\s]*#(?:r?fn)-[^)\s]+)\)"
)


def yaml_value(value: object) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return json.dumps(value, ensure_ascii=False)
    return json.dumps("" if value is None else str(value), ensure_ascii=False)


def sanitize_obsidian_markdown(content: str) -> str:
    return NAMU_FOOTNOTE_LINK_RE.sub(
        lambda match: f"[\\[{match.group(1)}\\]]({match.group(2)})",
        content,
    )


def safe_filename(stem: str) -> str:
    invalid_chars = '<>:"/\\|?*'
    cleaned = stem.translate(str.maketrans({char: "-" for char in invalid_chars}))
    cleaned = cleaned.rstrip(". ").strip()
    return cleaned or "untitled"


def build_filename(title: str, page_id: str, date: str = "") -> str:
    slug = safe_filename(to_slug(title))
    suffix = f"--{get_page_id_suffix(page_id)}"
    stem = f"{date}_{slug}{suffix}" if date else f"{slug}{suffix}"
    return f"{stem}.md"


def build_frontmatter(page: Page, title: str, extra_fields: list[tuple[str, object]]) -> str:
    page_id = get_page_id(page)
    fields = [
        ("title", title),
        *extra_fields,
        ("notion_url", page.get("url", "")),
        ("notion_page_id", page_id),
    ]
    lines = ["---"]
    for key, value in fields:
        lines.append(f"{key}: {yaml_value(value)}")
    lines.append("---")
    return "\n".join(lines)


def make_counts() -> MirrorCounts:
    return {"written": 0, "skipped": 0, "errors": 0}


def write_mirror_file(
    out_path: Path,
    content: str,
    overwrite: bool,
    counts: MirrorCounts,
) -> bool:
    if not overwrite and out_path.exists():
        counts["skipped"] += 1
        return False

    out_path.write_text(
        sanitize_obsidian_markdown(content),
        encoding="utf-8",
    )
    counts["written"] += 1
    return True


def append_log(log_file: Path, lines: list[str]) -> None:
    with log_file.open("a", encoding="utf-8") as handle:
        handle.writelines(lines)


def remove_legacy_index(paths: MirrorPaths) -> None:
    legacy_index = paths.mirror / "index.md"
    if legacy_index.exists():
        legacy_index.unlink()
