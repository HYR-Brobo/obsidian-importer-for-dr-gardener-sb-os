#!/usr/bin/env python3
"""
fetch.py — Notion → Obsidian mirror 복사

사용법:
  python fetch.py        # 없는 파일만 추가 (diary + diarybooks + PARA)
  python fetch.py --all  # 전체 덮어쓰기 (diary + diarybooks + PARA)
"""

import os
import sys
import json
import re
import argparse
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import requests
from dotenv import dotenv_values

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"
ENV_LOCAL_FILE = PROJECT_ROOT / ".env.local"


def load_project_env() -> None:
    layered_values: dict[str, str] = {}

    for env_file in (ENV_FILE, ENV_LOCAL_FILE):
        if not env_file.exists():
            continue
        for key, value in dotenv_values(env_file).items():
            if value is not None:
                layered_values[key] = value

    for key, value in layered_values.items():
        os.environ.setdefault(key, value)


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if value:
        return value
    raise RuntimeError(
        f"Missing required env var '{name}'. "
        "Set it in the process environment or an untracked .env/.env.local file."
    )


load_project_env()


Page = dict
PageList = list[dict]
PageMap = dict[str, list[dict]]
MirrorCounts = dict[str, int]
RelationLookup = dict[str, dict[str, str]]
PageRenderer = Callable[[dict], tuple[str, str]]
StatePageMap = dict[str, dict[str, str]]
PropertyNames = str | tuple[str, ...] | list[str]


@dataclass(frozen=True)
class MirrorPaths:
    vault: Path
    mirror: Path
    diary_dir: Path
    log_file: Path
    state_file: Path


@dataclass(frozen=True)
class RunOptions:
    overwrite: bool
    incremental: bool
    mode: str
    limit: int | None
    prune: bool
    sync_started_at: str
    show_prune_notice: bool = False


@dataclass(frozen=True)
class MirrorSnapshot:
    diary_pages: PageList
    para_pages: PageMap
    link_context: dict
    managed_pages: dict[str, StatePageMap]
    retired_page_ids: dict[str, list[str]]


def resolve_vault_path(raw_path: str) -> Path:
    raw_path = raw_path.strip()
    normalized = raw_path.replace("\\", "/")

    if os.name == "nt":
        mnt_match = re.match(r"^/mnt/([a-zA-Z])/(.+)$", normalized)
        if mnt_match:
            mapped = Path(f"{mnt_match.group(1).upper()}:/{mnt_match.group(2)}")
            if mapped.exists() or mapped.parent.exists():
                return mapped

        drive_match = re.match(r"^/([a-zA-Z])/(.+)$", normalized)
        if drive_match:
            mapped = Path(f"{drive_match.group(1).upper()}:/{drive_match.group(2)}")
            if mapped.exists() or mapped.parent.exists():
                return mapped

    candidate = Path(raw_path).expanduser()
    if candidate.exists():
        return candidate

    return candidate

NOTION_API_KEY = require_env("NOTION_API_KEY")
NOTION_DIARY_DB_ID = require_env("NOTION_DIARY_DB_ID")
NOTION_DIARYBOOKS_DB_ID = require_env("NOTION_DIARYBOOKS_DB_ID")
RAW_VAULT = require_env("OBSIDIAN_VAULT")
VAULT = resolve_vault_path(RAW_VAULT)
PATHS = MirrorPaths(
    vault=VAULT,
    mirror=VAULT / "mirror",
    diary_dir=VAULT / "mirror" / "diary",
    log_file=VAULT / "mirror" / "log.md",
    state_file=VAULT / "mirror" / ".state.json",
)
MIRROR = PATHS.mirror
DIARY_DIR = PATHS.diary_dir
LOG_FILE = PATHS.log_file
STATE_FILE = PATHS.state_file

HEADERS = {
    "Authorization": f"Bearer {NOTION_API_KEY}",
    "Notion-Version": "2022-06-28",
    "Content-Type": "application/json",
}

PARA_DATABASES = {
    "diarybooks": {"id": NOTION_DIARYBOOKS_DB_ID,             "label": "일기장"},
    "areas":    {"id": require_env("NOTION_AREAS_DB_ID"),    "label": "영역·자원"},
    "goals":    {"id": require_env("NOTION_GOALS_DB_ID"),    "label": "목표"},
    "projects": {"id": require_env("NOTION_PROJECTS_DB_ID"), "label": "프로젝트"},
    "tasks":    {"id": require_env("NOTION_TASKS_DB_ID"),    "label": "할일"},
    "notes":    {"id": require_env("NOTION_NOTES_DB_ID"),    "label": "노트"},
    "books":    {"id": require_env("NOTION_BOOKS_DB_ID"),    "label": "책"},
}
MANAGED_SECTIONS = ["diary", *PARA_DATABASES.keys()]
NAMU_FOOTNOTE_LINK_RE = re.compile(
    r"\[\[([^\]\n]+)\]\]\((https://namu\.wiki/w/[^)\s]*#(?:r?fn)-[^)\s]+)\)"
)
FRONTMATTER_NOTION_URL_RE = re.compile(
    r"(^|\n)(source|notion_url):\s*(https://(?:www\.)?notion\.so/\S+)"
)
NOTION_URL_MARKER = "notion.so/"
NOTION_PAGE_ID_RE = re.compile(r"([0-9a-fA-F]{32})")
RELATION_PROPERTY_CACHE: dict[tuple[str, str], list[dict]] = {}
SYNC_OVERLAP_SECONDS = 60
NOTION_RETRY_ATTEMPTS = 4
NOTION_RETRY_BACKOFF_SECONDS = 1.5
AREA_RELATION_PROPERTIES = ("영역 · 자원", "영역·자원")
TASK_RELATION_PROPERTIES = ("할 일", "할일")
NOTE_RELATION_PROPERTIES = ("노트",)
RELATED_NOTE_RELATION_PROPERTIES = ("연결된 노트", "노트")
BOOK_RELATION_PROPERTIES = ("연결된 책", "책")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_iso_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


# ── Notion API ────────────────────────────────────────────────────────────────

def is_live_page(page: dict) -> bool:
    return not page.get("in_trash", False) and not page.get("archived", False)


def notion_request(
    method: str,
    url: str,
    *,
    json_body: dict | None = None,
    params: dict | None = None,
    timeout: int = 30,
    request_name: str = "Notion API",
) -> requests.Response:
    for attempt in range(1, NOTION_RETRY_ATTEMPTS + 1):
        try:
            resp = requests.request(
                method,
                url,
                headers=HEADERS,
                json=json_body,
                params=params,
                timeout=timeout,
            )
        except requests.RequestException as exc:
            if attempt >= NOTION_RETRY_ATTEMPTS:
                raise
            wait_seconds = NOTION_RETRY_BACKOFF_SECONDS * attempt
            print(
                f"  {request_name} retry {attempt}/{NOTION_RETRY_ATTEMPTS - 1} "
                f"after {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            time.sleep(wait_seconds)
            continue

        if resp.ok:
            return resp

        should_retry = resp.status_code == 429 or 500 <= resp.status_code < 600
        if should_retry and attempt < NOTION_RETRY_ATTEMPTS:
            retry_after = resp.headers.get("Retry-After")
            wait_seconds = (
                float(retry_after)
                if retry_after
                else NOTION_RETRY_BACKOFF_SECONDS * attempt
            )
            print(
                f"  {request_name} retry {attempt}/{NOTION_RETRY_ATTEMPTS - 1} "
                f"after HTTP {resp.status_code}",
                file=sys.stderr,
            )
            time.sleep(wait_seconds)
            continue

        print(
            f"  {request_name} error {resp.status_code}: {resp.text}",
            file=sys.stderr,
        )
        resp.raise_for_status()

    raise RuntimeError(f"{request_name} exhausted retries without a response")


def query_db(
    db_id: str,
    sort_by_date: bool = False,
    label: str = "",
    limit: int | None = None,
) -> list[dict]:
    sorts = [{"property": "날짜", "direction": "descending"}] if sort_by_date else None
    return query_db_filtered(
        db_id,
        sorts=sorts,
        label=label,
        limit=limit,
    )


def query_db_filtered(
    db_id: str,
    filter_obj: dict | None = None,
    sorts: list[dict] | None = None,
    label: str = "",
    limit: int | None = None,
    live_only: bool = True,
) -> list[dict]:
    url = f"https://api.notion.com/v1/databases/{db_id}/query"
    pages, has_more, cursor = [], True, None
    while has_more:
        body: dict = {}
        if sorts is not None:
            body["sorts"] = sorts
        if filter_obj is not None:
            body["filter"] = filter_obj
        if limit is not None:
            remaining = limit - len(pages)
            if remaining <= 0:
                break
            body["page_size"] = min(100, remaining)
        else:
            body["page_size"] = 100
        if cursor:
            body["start_cursor"] = cursor
        resp = notion_request(
            "POST",
            url,
            json_body=body,
            timeout=30,
            request_name=f"{label or 'database'} query",
        )
        data = resp.json()
        batch = data["results"]
        if live_only:
            pages.extend(page for page in batch if is_live_page(page))
        else:
            pages.extend(batch)
        has_more = data.get("has_more", False)
        cursor = data.get("next_cursor")
        if limit is not None and len(pages) >= limit:
            return pages[:limit]
        if label and has_more:
            print(f"  {label}: {len(pages)}개 로드 중...", flush=True)
    return pages


def get_blocks(block_id: str) -> list[dict]:
    url = f"https://api.notion.com/v1/blocks/{block_id}/children"
    blocks, has_more, cursor = [], True, None
    while has_more:
        params = {"page_size": 100}
        if cursor:
            params["start_cursor"] = cursor
        resp = notion_request(
            "GET",
            url,
            params=params,
            timeout=30,
            request_name=f"block children {block_id}",
        )
        data = resp.json()
        blocks.extend(data["results"])
        has_more = data.get("has_more", False)
        cursor = data.get("next_cursor")
    return blocks


def get_relation_property_items(page_id: str, property_id: str) -> list[dict]:
    cache_key = (page_id, property_id)
    cached = RELATION_PROPERTY_CACHE.get(cache_key)
    if cached is not None:
        return cached

    url = f"https://api.notion.com/v1/pages/{page_id}/properties/{quote(property_id, safe='%')}"
    relations: list[dict] = []
    has_more = True
    cursor = None

    while has_more:
        params = {"page_size": 100}
        if cursor:
            params["start_cursor"] = cursor
        resp = notion_request(
            "GET",
            url,
            params=params,
            timeout=30,
            request_name=f"relation property {page_id}/{property_id}",
        )
        data = resp.json()

        if data.get("object") != "list":
            break

        for item in data.get("results", []):
            relation = item.get("relation")
            if relation and relation.get("id"):
                relations.append({"id": relation["id"]})

        has_more = data.get("has_more", False)
        cursor = data.get("next_cursor")

    RELATION_PROPERTY_CACHE[cache_key] = relations
    return relations


def iter_property_names(prop_names: PropertyNames) -> list[str]:
    if isinstance(prop_names, str):
        return [prop_names]
    return [name for name in prop_names if name]


def sanitize_obsidian_markdown(content: str) -> str:
    # Escape bracketed NamuWiki footnote links so Obsidian doesn't treat them
    # as wikilinks like [[7]].
    return NAMU_FOOTNOTE_LINK_RE.sub(
        lambda match: f"[\\[{match.group(1)}\\]]({match.group(2)})",
        content,
    )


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


def to_vault_link_target(path: Path) -> str:
    return path.relative_to(PATHS.vault).with_suffix("").as_posix()


def unique_target(targets: list[str]) -> str | None:
    if len(targets) == 1:
        return targets[0]
    return None


def build_local_link_index() -> dict:
    local_by_page_id: dict[str, str] = {}
    notes_by_slug: dict[str, set[str]] = {}
    notes_root = PATHS.vault / "notes"

    if notes_root.exists():
        for path in notes_root.rglob("*.md"):
            if not path.is_file():
                continue
            notes_by_slug.setdefault(to_slug(path.stem), set()).add(
                to_vault_link_target(path)
            )

    for path in PATHS.vault.rglob("*.md"):
        if ".obsidian" in path.parts or not path.is_file():
            continue
        try:
            head = path.read_text(encoding="utf-8")[:4000]
        except Exception:
            continue
        match = FRONTMATTER_NOTION_URL_RE.search(head)
        if not match:
            continue
        page_id = extract_notion_page_id(match.group(3))
        if page_id and page_id not in local_by_page_id:
            local_by_page_id[page_id] = to_vault_link_target(path)

    return {
        "local_by_page_id": local_by_page_id,
        "notes_by_slug": {
            slug: sorted(targets)
            for slug, targets in notes_by_slug.items()
        },
    }


def build_future_link_index(managed_pages: dict[str, StatePageMap]) -> dict[str, str]:
    future_by_page_id: dict[str, str] = {}
    for pages in managed_pages.values():
        for page_id, entry in pages.items():
            path = entry.get("path", "")
            if page_id and path:
                future_by_page_id[page_id] = (Path("mirror") / Path(path)).with_suffix("").as_posix()

    return future_by_page_id


def build_link_context(managed_pages: dict[str, StatePageMap]) -> dict:
    local_index = build_local_link_index()
    return {
        **local_index,
        "future_by_page_id": build_future_link_index(managed_pages),
    }


def resolve_obsidian_page_link(
    text: str,
    page_id: str,
    link_context: dict | None = None,
) -> str | None:
    if not page_id or link_context is None:
        return None

    target = link_context["future_by_page_id"].get(page_id)
    if not target:
        target = link_context["local_by_page_id"].get(page_id)
    if not target and text:
        target = unique_target(link_context["notes_by_slug"].get(to_slug(text), []))
    if not target:
        return None

    alias = text or page_id
    return f"[[{target}|{alias}]]"


def extract_rich_text_reference_id(rt: dict) -> str | None:
    href_page_id = extract_notion_page_id(rt.get("href", ""))
    if href_page_id:
        return href_page_id

    mention = rt.get("mention") or {}
    mention_type = mention.get("type")
    if mention_type == "page":
        return normalize_notion_page_id((mention.get("page") or {}).get("id", ""))

    return None


# ── 블록 → 마크다운 ────────────────────────────────────────────────────────────

def rich_text_to_md(rich_texts: list[dict], link_context: dict | None = None) -> str:
    parts = []
    for rt in rich_texts:
        plain_text = rt.get("plain_text", "")
        ann = rt.get("annotations", {})
        href = rt.get("href")
        reference_id = extract_rich_text_reference_id(rt)
        text = resolve_obsidian_page_link(plain_text, reference_id or "", link_context)
        if text is None:
            if href:
                text = f"[{plain_text}]({href})"
            else:
                text = plain_text
        if ann.get("bold"):          text = f"**{text}**"
        if ann.get("italic"):        text = f"*{text}*"
        if ann.get("strikethrough"): text = f"~~{text}~~"
        if ann.get("code"):          text = f"`{text}`"
        parts.append(text)
    return "".join(parts)


def block_to_md(
    block: dict,
    depth: int = 0,
    link_context: dict | None = None,
    expand_toggles: bool = False,
) -> str:
    btype = block.get("type", "")
    indent = "  " * depth
    data = block.get(btype, {})

    if btype == "paragraph":
        text = rich_text_to_md(data.get("rich_text", []), link_context=link_context)
        return f"{indent}{text}\n" if text.strip() else "\n"
    if btype in ("heading_1", "heading_2", "heading_3"):
        level = int(btype[-1])
        return f"\n{'#' * level} {rich_text_to_md(data.get('rich_text', []), link_context=link_context)}\n\n"
    if btype == "bulleted_list_item":
        return f"{indent}- {rich_text_to_md(data.get('rich_text', []), link_context=link_context)}\n"
    if btype == "numbered_list_item":
        return f"{indent}1. {rich_text_to_md(data.get('rich_text', []), link_context=link_context)}\n"
    if btype == "to_do":
        checked = "x" if data.get("checked") else " "
        return f"{indent}- [{checked}] {rich_text_to_md(data.get('rich_text', []), link_context=link_context)}\n"
    if btype == "quote":
        return f"{indent}> {rich_text_to_md(data.get('rich_text', []), link_context=link_context)}\n"
    if btype == "callout":
        icon = data.get("icon") or {}
        emoji = icon.get("emoji", "💡") if icon.get("type") == "emoji" else "💡"
        return f"{indent}> {emoji} {rich_text_to_md(data.get('rich_text', []), link_context=link_context)}\n"
    if btype == "code":
        lang = data.get("language", "")
        return f"```{lang}\n{rich_text_to_md(data.get('rich_text', []), link_context=link_context)}\n```\n"
    if btype == "divider":
        return "---\n"
    if btype == "image":
        url = data.get("external", {}).get("url") or data.get("file", {}).get("url", "")
        caption = rich_text_to_md(data.get("caption", []), link_context=link_context)
        return f"![{caption}]({url})\n"
    if btype == "toggle":
        text = rich_text_to_md(data.get("rich_text", []), link_context=link_context)
        if expand_toggles:
            heading_level = min(depth + 3, 6)
            return f"\n{'#' * heading_level} {text}\n\n" if text.strip() else ""
        return f"{indent}<details><summary>{text}</summary>\n"
    return ""


def blocks_to_markdown(
    blocks: list[dict],
    depth: int = 0,
    link_context: dict | None = None,
    expand_toggles: bool = False,
) -> str:
    lines = []
    for block in blocks:
        try:
            md = block_to_md(
                block,
                depth,
                link_context=link_context,
                expand_toggles=expand_toggles,
            )
        except Exception as e:
            print(
                f"  block render error ({block.get('type', 'unknown')}:{block.get('id', '')}): {e}",
                file=sys.stderr,
            )
            md = ""
        if md:
            lines.append(md)
        if block.get("has_children"):
            try:
                children = get_blocks(block["id"])
                if expand_toggles and block.get("type") == "toggle":
                    # Expanded toggles become headings, so their children should
                    # render as normal body content instead of staying indented
                    # under the original toggle/list nesting.
                    child_depth = 0
                else:
                    child_depth = depth + 1
                child_md = blocks_to_markdown(
                    children,
                    child_depth,
                    link_context=link_context,
                    expand_toggles=expand_toggles,
                )
                if child_md:
                    lines.append(child_md)
                    if block.get("type") == "toggle" and not expand_toggles:
                        lines.append("</details>\n")
            except Exception as e:
                lines.append(f"> ⚠️ 하위 블록 로드 실패: {e}\n")
    return "".join(lines)


# ── 유틸 ──────────────────────────────────────────────────────────────────────

def to_slug(title: str, max_len: int = 60) -> str:
    slug = re.sub(r'[^\w\sㄱ-ㅎㅏ-ㅣ가-힣-]', "", title)
    slug = re.sub(r'[\s_]+', "-", slug)
    slug = re.sub(r'-+', "-", slug)
    return slug.strip("-")[:max_len].rstrip("-") or "untitled"


def safe_filename(stem: str) -> str:
    invalid_chars = '<>:"/\\|?*'
    cleaned = stem.translate(str.maketrans({char: "-" for char in invalid_chars}))
    cleaned = cleaned.rstrip(". ").strip()
    return cleaned or "untitled"


def build_filename(title: str, date: str = "") -> str:
    stem = f"{date}_{to_slug(title)}" if date else to_slug(title)
    return f"{safe_filename(stem)}.md"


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
    val = ((props.get(key) or {}).get("date") or {}).get("start", "")
    return val[:10] if val else ""


def fmt_list(links: list[str]) -> str:
    return "\n".join(f"- {l}" for l in links) if links else "_없음_"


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


def render_page_body(
    page: Page,
    link_context: dict | None = None,
    suppress_errors: bool = False,
    expand_toggles: bool = False,
) -> str:
    try:
        return blocks_to_markdown(
            get_blocks(page["id"]),
            link_context=link_context,
            expand_toggles=expand_toggles,
        ).strip()
    except Exception as e:
        if suppress_errors:
            print(
                f"  page body render error ({page.get('id', '')}): {e}",
                file=sys.stderr,
            )
            return ""
        raise


def append_log(lines: list[str]):
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.writelines(lines)


def normalize_state_page_entry(page_id: str, entry: str | dict) -> dict[str, str]:
    if isinstance(entry, str):
        return {
            "page_id": page_id,
            "path": entry,
            "title": "",
            "last_edited_time": "",
        }
    return {
        "page_id": page_id,
        "path": entry.get("path", ""),
        "title": entry.get("title", ""),
        "last_edited_time": entry.get("last_edited_time", ""),
    }


def make_state_section(
    pages: dict | None = None,
    known_paths: list[str] | None = None,
    last_successful_sync_at: str | None = None,
) -> dict:
    return {
        "pages": pages or {},
        "known_paths": known_paths or [],
        "last_successful_sync_at": last_successful_sync_at,
    }


def empty_state() -> dict:
    return {
        "last_run": None,
        "managed": {section: make_state_section() for section in MANAGED_SECTIONS},
    }


def load_state() -> dict:
    state = empty_state()
    if not STATE_FILE.exists():
        return state

    try:
        raw = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return state

    state["last_run"] = raw.get("last_run")
    managed = raw.get("managed", {})
    for section in MANAGED_SECTIONS:
        section_raw = managed.get(section, {})
        pages = {
            page_id: normalize_state_page_entry(page_id, entry)
            for page_id, entry in (section_raw.get("pages", {}) or {}).items()
        }
        has_existing_section_state = section in managed
        state["managed"][section] = make_state_section(
            pages=pages,
            known_paths=section_raw.get("known_paths", []),
            last_successful_sync_at=(
                section_raw.get("last_successful_sync_at") or raw.get("last_run")
                if has_existing_section_state
                else None
            ),
        )
    return state


def save_state(state: dict):
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def is_within_mirror(path: Path) -> bool:
    mirror_root = MIRROR.resolve(strict=False)
    resolved = path.resolve(strict=False)
    return resolved == mirror_root or mirror_root in resolved.parents


def delete_managed_file(rel_path: str) -> bool:
    target = MIRROR / Path(rel_path)
    if not is_within_mirror(target):
        return False
    if target.exists() and target.is_file():
        target.unlink()
        return True
    return False


def build_output_relpath(section: str, page: dict) -> str:
    title = get_title(page)
    date = get_date(page["properties"], "날짜") if section in {"diary", "tasks"} else ""
    return f"{section}/{build_filename(title, date)}"


def build_state_page_entry(section: str, page: dict) -> dict[str, str]:
    page_id = normalize_notion_page_id(page.get("id", "")) or page.get("id", "")
    return {
        "page_id": page_id,
        "path": build_output_relpath(section, page),
        "title": get_title(page),
        "last_edited_time": page.get("last_edited_time", ""),
    }


def build_managed_pages(section: str, pages: list[dict]) -> StatePageMap:
    return {
        entry["page_id"]: entry
        for page in pages
        if (entry := build_state_page_entry(section, page)).get("page_id")
    }


def build_incremental_filter(start_time: str, end_time: str) -> dict:
    return {
        "and": [
            {
                "timestamp": "last_edited_time",
                "last_edited_time": {"on_or_after": start_time},
            },
            {
                "timestamp": "last_edited_time",
                "last_edited_time": {"before": end_time},
            },
        ]
    }


def get_section_cursor(section_state: dict) -> str | None:
    if not section_state.get("pages") and not section_state.get("known_paths"):
        return None

    raw_cursor = section_state.get("last_successful_sync_at")
    parsed = parse_iso_datetime(raw_cursor)
    if parsed is None:
        return None
    return to_iso_z(parsed - timedelta(seconds=SYNC_OVERLAP_SECONDS))


def collect_retired_page_ids(pages: list[dict]) -> list[str]:
    return [
        normalize_notion_page_id(page.get("id", "")) or page.get("id", "")
        for page in pages
        if not is_live_page(page)
    ]


def merge_managed_pages(
    prev_pages: StatePageMap,
    changed_pages: StatePageMap,
    retired_page_ids: list[str],
) -> StatePageMap:
    merged = {
        page_id: normalize_state_page_entry(page_id, entry)
        for page_id, entry in prev_pages.items()
    }
    for page_id, entry in changed_pages.items():
        merged[page_id] = normalize_state_page_entry(page_id, entry)
    for page_id in retired_page_ids:
        merged.pop(page_id, None)
    return merged


def is_managed_markdown_file(path: Path) -> bool:
    if not path.is_file() or path.suffix.lower() != ".md":
        return False
    try:
        head = path.read_text(encoding="utf-8")[:2000]
    except Exception:
        return False
    return bool(re.search(r"(^|\n)(source|notion_url): https://(www\.)?notion\.so/", head))


def discover_local_managed_paths(section: str) -> list[str]:
    section_dir = MIRROR / section
    if not section_dir.exists():
        return []
    return sorted(
        file.relative_to(MIRROR).as_posix()
        for file in section_dir.glob("*.md")
        if is_managed_markdown_file(file)
    )


def sync_state_section(
    section: str,
    prev_section: dict,
    current_pages: StatePageMap,
    prune: bool,
) -> tuple[dict, list[str]]:
    prev_known = set(prev_section.get("known_paths", []))
    if not prev_known and not prev_section.get("pages"):
        prev_known = set(discover_local_managed_paths(section))
    current_paths = {page["path"] for page in current_pages.values() if page.get("path")}
    known_paths = prev_known | current_paths
    deleted_paths: list[str] = []

    if prune:
        stale_paths = sorted(known_paths - current_paths)
        for rel_path in stale_paths:
            if delete_managed_file(rel_path):
                deleted_paths.append(rel_path)
        known_paths = current_paths

    next_section = make_state_section(
        pages=current_pages,
        known_paths=sorted(known_paths),
        last_successful_sync_at=prev_section.get("last_successful_sync_at"),
    )
    return next_section, deleted_paths


# ── diary ─────────────────────────────────────────────────────────────────────

def diary_to_mirror(
    page: dict,
    lookup: RelationLookup | None = None,
    link_context: dict | None = None,
) -> tuple[str, str]:
    props = page["properties"]
    title_rt = props.get("제목", {}).get("title", [])
    title = rich_text_to_md(title_rt) if title_rt else "(제목 없음)"
    date = get_date(props, "날짜")
    highlight_rt = props.get("오늘의 하이라이트", {}).get("rich_text", [])
    highlight = rich_text_to_md(highlight_rt) if highlight_rt else ""
    favorite = props.get("즐겨찾기", {}).get("checkbox", False)
    diarybooks = resolve_page_relations(page, "일기장", lookup or {})
    notion_url = page["url"]
    body = render_page_body(page, link_context=link_context)
    filename = build_filename(title, date)
    highlight_line = f'highlight: "{highlight}"' if highlight else 'highlight: ""'
    highlight_body = f"\n**하이라이트:** {highlight}\n" if highlight else ""
    content = f"""---
title: "{title}"
date: {date}
source: {notion_url}
{highlight_line}
favorite: {str(favorite).lower()}
tags: [일기]
---

# {title}

**날짜:** {date}{highlight_body}

## 일기장

{fmt_list(diarybooks)}

{body}
"""
    return filename, content


def query_section_pages(
    section: str,
    db_id: str,
    label: str,
    options: RunOptions,
    section_state: dict,
    sort_by_date: bool = False,
) -> tuple[list[dict], list[str], StatePageMap]:
    cursor = get_section_cursor(section_state) if options.incremental else None
    sorts = [{"property": "날짜", "direction": "descending"}] if sort_by_date else None
    if cursor:
        pages = query_db_filtered(
            db_id,
            filter_obj=build_incremental_filter(cursor, options.sync_started_at),
            sorts=sorts,
            label=label,
            limit=options.limit,
            live_only=False,
        )
    else:
        pages = query_db(
            db_id,
            sort_by_date=sort_by_date,
            label=label,
            limit=options.limit,
        )
    live_pages = [page for page in pages if is_live_page(page)]
    retired_page_ids = collect_retired_page_ids(pages)
    changed_pages = build_managed_pages(section, live_pages)
    return live_pages, retired_page_ids, changed_pages


def query_diary_snapshot(
    options: RunOptions,
    section_state: dict,
) -> tuple[list[dict], list[str], StatePageMap]:
    print("일기 조회 중.." + (f" [최대 {options.limit}개]" if options.limit else ""))
    pages, retired_page_ids, changed_pages = query_section_pages(
        "diary",
        NOTION_DIARY_DB_ID,
        "일기",
        options,
        section_state,
        sort_by_date=True,
    )
    print(f"  {len(pages)}개 항목 발견")
    return pages, retired_page_ids, changed_pages


def fetch_diary(
    pages: list[dict],
    overwrite: bool,
    lookup: RelationLookup | None = None,
    link_context: dict | None = None,
) -> dict:
    DIARY_DIR.mkdir(parents=True, exist_ok=True)
    counts = make_counts()
    for page in pages:
        props = page["properties"]
        title_rt = props.get("제목", {}).get("title", [])
        title = rich_text_to_md(title_rt) if title_rt else "(제목 없음)"
        date = get_date(props, "날짜")
        filename = build_filename(title, date)

        if not overwrite and (DIARY_DIR / filename).exists():
            counts["skipped"] += 1
            continue

        print(f"  → {filename}")
        try:
            filename, content = diary_to_mirror(
                page,
                lookup=lookup,
                link_context=link_context,
            )
            write_mirror_file(DIARY_DIR / filename, content, overwrite, counts)
        except Exception as e:
            counts["errors"] += 1
            print(f"    오류: {e}", file=sys.stderr)

    if counts["skipped"]:
        print(f"  {counts['skipped']}개 스킵 (이미 존재)")

    return counts


# ── PARA ──────────────────────────────────────────────────────────────────────

def build_lookup(managed_pages: dict[str, StatePageMap]) -> RelationLookup:
    lookup: RelationLookup = {}
    for pages in managed_pages.values():
        for page_id, entry in pages.items():
            path = entry.get("path", "")
            if not path:
                continue
            target = (Path("mirror") / Path(path)).with_suffix("").as_posix()
            lookup[page_id] = {"title": entry.get("title", ""), "target": target}
    return lookup


def resolve_relations(
    relation_list: list[dict],
    lookup: RelationLookup,
) -> list[str]:
    links = []
    for r in relation_list:
        relation_id = normalize_notion_page_id(r.get("id", "")) or r.get("id", "")
        info = lookup.get(relation_id)
        if info:
            links.append(f"[[{info['target']}|{info['title']}]]")
    return links


def get_page_relations(page: dict, prop_names: PropertyNames) -> list[dict]:
    props = page.get("properties") or {}
    for prop_name in iter_property_names(prop_names):
        prop = props.get(prop_name) or {}
        relation_list = prop.get("relation", [])

        if prop.get("type") != "relation":
            continue

        if not prop.get("has_more"):
            return relation_list

        page_id = page.get("id", "")
        property_id = prop.get("id", "")
        if not page_id or not property_id:
            return relation_list

        try:
            full_relations = get_relation_property_items(page_id, property_id)
        except Exception:
            return relation_list

        return full_relations or relation_list

    return []


def resolve_page_relations(
    page: dict,
    prop_names: PropertyNames,
    lookup: RelationLookup,
) -> list[str]:
    return resolve_relations(get_page_relations(page, prop_names), lookup)


def area_to_mirror(page: dict, lookup: dict) -> tuple[str, str]:
    props = page["properties"]
    title = get_title(page)
    status = get_status(props)
    goals    = resolve_page_relations(page, "목표", lookup)
    projects = resolve_page_relations(page, "프로젝트", lookup)
    notes    = resolve_page_relations(page, NOTE_RELATION_PROPERTIES, lookup)
    content = f"""---
title: "{title}"
type: area
status: {status}
notion_url: {page["url"]}
---

# {title}

**상태:** {status}

## 목표

{fmt_list(goals)}

## 프로젝트

{fmt_list(projects)}

## 노트

{fmt_list(notes)}
"""
    return build_filename(title), content


def diarybook_to_mirror(page: dict, lookup: dict) -> tuple[str, str]:
    title = get_title(page)
    diaries = resolve_page_relations(page, "일기", lookup)
    diary_count = len(get_page_relations(page, "일기"))
    content = f"""---
title: "{title}"
type: diarybook
diary_count: {diary_count}
notion_url: {page["url"]}
---

# {title}

**일기 개수:** {diary_count}

## 일기

{fmt_list(diaries)}
"""
    return build_filename(title), content


def goal_to_mirror(page: dict, lookup: dict) -> tuple[str, str]:
    props = page["properties"]
    title   = get_title(page)
    status  = get_status(props)
    year    = get_select(props, "연간 목표")
    quarter = get_select(props, "분기 목표")
    start   = get_date(props, "시작일")
    end     = get_date(props, "종료일")
    areas    = resolve_page_relations(page, AREA_RELATION_PROPERTIES, lookup)
    projects = resolve_page_relations(page, "프로젝트", lookup)
    content = f"""---
title: "{title}"
type: goal
status: {status}
year: {year}
quarter: {quarter}
start: {start}
end: {end}
notion_url: {page["url"]}
---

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
    return build_filename(title), content


def project_to_mirror(
    page: dict,
    lookup: dict,
    link_context: dict | None = None,
) -> tuple[str, str]:
    props = page["properties"]
    title  = get_title(page)
    status = get_status(props)
    start  = get_date(props, "시작일")
    end    = get_date(props, "종료일")
    areas  = resolve_page_relations(page, AREA_RELATION_PROPERTIES, lookup)
    goals  = resolve_page_relations(page, "목표", lookup)
    tasks  = resolve_page_relations(page, TASK_RELATION_PROPERTIES, lookup)
    notes  = resolve_page_relations(page, NOTE_RELATION_PROPERTIES, lookup)
    body = render_page_body(
        page,
        link_context=link_context,
    )
    content = f"""---
title: "{title}"
type: project
status: {status}
start: {start}
end: {end}
notion_url: {page["url"]}
---

# {title}

| | |
|---|---|
| 상태 | {status} |
| 시작 | {start} |
| 종료 | {end} |

## 영역·자원

{fmt_list(areas)}

## 목표

{fmt_list(goals)}

## 할일

{fmt_list(tasks)}

## 노트

{fmt_list(notes)}
"""
    if body:
        content += f"\n## 메모\n\n{body}\n"
    return build_filename(title), content


def task_to_mirror(page: dict, lookup: dict) -> tuple[str, str]:
    props = page["properties"]
    title    = get_title(page)
    done     = (props.get("완료") or {}).get("checkbox", False)
    date     = get_date(props, "날짜")
    clarify  = get_select(props, "명료화")
    contexts = [o["name"] for o in (props.get("다음 행동 상황") or {}).get("multi_select", [])]
    projects = resolve_page_relations(page, "프로젝트", lookup)
    notes    = resolve_page_relations(page, RELATED_NOTE_RELATION_PROPERTIES, lookup)
    display_title = f"~~{title}~~" if done else title
    filename = build_filename(title, date)
    content = f"""---
title: "{title}"
type: task
done: {str(done).lower()}
date: {date}
clarify: {clarify}
contexts: {json.dumps(contexts, ensure_ascii=False)}
notion_url: {page["url"]}
---

# {display_title}

| | |
|---|---|
| 완료 | {"✅" if done else "⬜"} |
| 날짜 | {date} |
| 명료화 | {clarify} |
| 상황 | {", ".join(contexts)} |

## 프로젝트

{fmt_list(projects)}

## 연결된 노트

{fmt_list(notes)}
"""
    return filename, content


def note_to_mirror(
    page: dict,
    lookup: dict,
    link_context: dict | None = None,
) -> tuple[str, str]:
    props = page["properties"]
    title       = get_title(page)
    note_status = get_status(props, "노트 상태")
    category    = get_select(props, "분류")
    created     = (props.get("생성 일시") or {}).get("created_time", "")[:10]
    areas         = resolve_page_relations(page, AREA_RELATION_PROPERTIES, lookup)
    projects      = resolve_page_relations(page, "프로젝트", lookup)
    tasks         = resolve_page_relations(page, TASK_RELATION_PROPERTIES, lookup)
    related_notes = resolve_page_relations(page, RELATED_NOTE_RELATION_PROPERTIES, lookup)
    books         = resolve_page_relations(page, BOOK_RELATION_PROPERTIES, lookup)
    body = render_page_body(
        page,
        link_context=link_context,
        expand_toggles=note_status.strip() == "스택 노트",
    )
    content = f"""---
title: "{title}"
type: note
note_status: {note_status}
category: {category}
created: {created}
notion_url: {page["url"]}
---

# {title}

**상태:** {note_status} | **분류:** {category} | **생성:** {created}

## 영역·자원

{fmt_list(areas)}

## 프로젝트

{fmt_list(projects)}

## 연결된 할일

{fmt_list(tasks)}

## 연결된 노트

{fmt_list(related_notes)}

## 연결된 책

{fmt_list(books)}
"""
    if body:
        content += f"\n## 내용\n\n{body}\n"
    return build_filename(title), content


def book_to_mirror(
    page: dict,
    lookup: dict,
    link_context: dict | None = None,
) -> tuple[str, str]:
    props = page["properties"]
    title = get_title(page)
    status = get_status(props)
    related_notes = resolve_page_relations(page, RELATED_NOTE_RELATION_PROPERTIES, lookup)
    body = render_page_body(
        page,
        link_context=link_context,
        expand_toggles=True,
    )
    content = f"""---
title: "{title}"
type: book
status: {status}
notion_url: {page["url"]}
---

# {title}

**상태:** {status}

## 연결된 노트

{fmt_list(related_notes)}
"""
    if body:
        content += f"\n## 내용\n\n{body}\n"
    return build_filename(title), content


def query_para_snapshot(
    options: RunOptions,
    state: dict,
) -> tuple[dict[str, list[dict]], dict[str, list[str]], dict[str, StatePageMap]]:
    print("참조 DB 조회 중.." + (f" [DB별 최대 {options.limit}개]" if options.limit else ""))
    all_pages: dict[str, list[dict]] = {}
    retired_page_ids: dict[str, list[str]] = {}
    changed_pages: dict[str, StatePageMap] = {}
    for db_key, db_info in PARA_DATABASES.items():
        print(f"  {db_info['label']}...", end=" ", flush=True)
        pages, retired_ids, section_changed = query_section_pages(
            db_key,
            db_info["id"],
            db_info["label"],
            options,
            state["managed"].get(db_key, make_state_section()),
        )
        all_pages[db_key] = pages
        retired_page_ids[db_key] = retired_ids
        changed_pages[db_key] = section_changed
        print(f"총 {len(pages)}개")
    return all_pages, retired_page_ids, changed_pages


def fetch_para(
    all_pages: dict[str, list[dict]],
    overwrite: bool,
    managed_pages: dict[str, StatePageMap],
    link_context: dict | None = None,
) -> dict:
    for db_key in PARA_DATABASES:
        (MIRROR / db_key).mkdir(parents=True, exist_ok=True)

    lookup = build_lookup(managed_pages)

    converters = build_para_renderers(lookup, link_context)

    counts = make_counts()
    for db_key, db_info in PARA_DATABASES.items():
        pages = all_pages[db_key]
        total = len(pages)
        print(f"{db_info['label']} 저장 중... ({total}개)", flush=True)
        for i, page in enumerate(pages, 1):
            try:
                filename, content = converters[db_key](page)
                out_path = MIRROR / db_key / filename
                write_mirror_file(out_path, content, overwrite, counts)
            except Exception as e:
                counts["errors"] += 1
                print(f"    오류 ({db_key}/{get_title(page)}): {e}", file=sys.stderr)
            if i % 100 == 0 or i == total:
                print(f"  {i}/{total}", flush=True)

    return counts


# ── main ──────────────────────────────────────────────────────────────────────

def build_para_renderers(
    lookup: RelationLookup,
    link_context: dict | None = None,
) -> dict[str, PageRenderer]:
    return {
        "diarybooks": lambda p: diarybook_to_mirror(p, lookup),
        "areas":    lambda p: area_to_mirror(p, lookup),
        "goals":    lambda p: goal_to_mirror(p, lookup),
        "projects": lambda p: project_to_mirror(p, lookup, link_context=link_context),
        "tasks":    lambda p: task_to_mirror(p, lookup),
        "notes":    lambda p: note_to_mirror(p, lookup, link_context=link_context),
        "books":    lambda p: book_to_mirror(p, lookup, link_context=link_context),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Notion → Obsidian mirror 복사")
    parser.add_argument("--all", action="store_true", help="전체 덮어쓰기")
    parser.add_argument("--test", action="store_true", help="DB별 10개만 처리")
    parser.add_argument("--prune", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args()


def build_run_options_v2(args: argparse.Namespace) -> RunOptions:
    incremental = not args.all and not args.test
    overwrite = True
    mode = "증분 갱신" if incremental else "전체 덮어쓰기"
    limit = 10 if args.test else None
    prune = limit is None
    if args.test:
        mode += f" [DB별 {limit}개]"
    else:
        mode += " [삭제 자동 동기화]"
    return RunOptions(
        overwrite=overwrite,
        incremental=incremental,
        mode=mode,
        limit=limit,
        prune=prune,
        sync_started_at=to_iso_z(utc_now()),
        show_prune_notice=args.prune,
    )


def print_run_header(options: RunOptions):
    print(f"[{options.mode}]\n")
    print(f"설정 파일: {ENV_FILE}")
    print(f"Vault 설정값: {RAW_VAULT}")
    if PATHS.vault != Path(RAW_VAULT).expanduser():
        print(f"Vault 경로 보정: {RAW_VAULT} -> {PATHS.vault}\n")
    else:
        print(f"Vault 적용 경로: {PATHS.vault}\n")
    if options.show_prune_notice:
        print("--prune 는 이제 기본 동작입니다.\n")


def append_fetch_log(
    snapshot: MirrorSnapshot,
    mode: str,
    diary_counts: MirrorCounts,
    deleted_paths: list[str],
):
    # 로그
    today = datetime.now().strftime("%Y-%m-%d")
    log_lines = [f"\n## [{today}] fetch | {mode}\n"]
    log_lines.append(f"- 일기: {diary_counts['written']}개 처리\n")
    for db_key, db_info in PARA_DATABASES.items():
        log_lines.append(f"- {db_info['label']}: {len(snapshot.para_pages[db_key])}개\n")
    if deleted_paths:
        log_lines.append(f"- 삭제 동기화: {len(deleted_paths)}개 삭제\n")
    append_log(log_lines)


def remove_legacy_index():
    legacy_index = PATHS.mirror / "index.md"
    if legacy_index.exists():
        legacy_index.unlink()


def print_summary(
    diary_counts: MirrorCounts,
    para_counts: MirrorCounts,
    deleted_paths: list[str],
    prune: bool,
):
    print(f"\n완료")
    print(
        f"  일기: {diary_counts['written']}개 처리, "
        f"{diary_counts['skipped']}개 스킵, "
        f"{diary_counts['errors']}개 오류"
    )
    print(
        f"  참조 DB: {para_counts['written']}개 처리, "
        f"{para_counts['skipped']}개 스킵, "
        f"{para_counts['errors']}개 오류"
    )
    if prune:
        print(f"  삭제 동기화: {len(deleted_paths)}개 삭제")


def merge_snapshot_section(
    section_state: dict,
    changed_pages: StatePageMap,
    retired_page_ids: list[str],
    incremental: bool,
) -> StatePageMap:
    if not incremental or get_section_cursor(section_state) is None:
        return changed_pages

    return merge_managed_pages(
        section_state.get("pages", {}),
        changed_pages,
        retired_page_ids,
    )


def query_snapshot_v2(options: RunOptions, state: dict) -> MirrorSnapshot:
    diary_pages, diary_retired, diary_changed = query_diary_snapshot(
        options,
        state["managed"].get("diary", make_state_section()),
    )

    print()

    para_pages, para_retired, para_changed = query_para_snapshot(options, state)
    retired_page_ids = {"diary": diary_retired, **para_retired}

    managed_pages: dict[str, StatePageMap] = {}
    for section in MANAGED_SECTIONS:
        section_state = state["managed"].get(section, make_state_section())
        changed_pages = diary_changed if section == "diary" else para_changed.get(section, {})
        managed_pages[section] = merge_snapshot_section(
            section_state,
            changed_pages,
            retired_page_ids.get(section, []),
            options.incremental,
        )

    link_context = build_link_context(managed_pages)

    print()
    return MirrorSnapshot(
        diary_pages=diary_pages,
        para_pages=para_pages,
        link_context=link_context,
        managed_pages=managed_pages,
        retired_page_ids=retired_page_ids,
    )


def sync_mirror_state_v2(
    snapshot: MirrorSnapshot,
    state: dict,
    options: RunOptions,
    diary_counts: MirrorCounts,
    para_counts: MirrorCounts,
) -> list[str]:
    deleted_paths: list[str] = []
    total_errors = diary_counts["errors"] + para_counts["errors"]
    if options.limit is not None:
        return deleted_paths

    if total_errors != 0:
        print("\n오류가 있어 .state.json 갱신과 삭제 동기화를 건너뜁니다.", file=sys.stderr)
        return deleted_paths

    next_state = empty_state()
    next_state["last_run"] = options.sync_started_at

    for section in MANAGED_SECTIONS:
        prev_section = state["managed"].get(section, make_state_section())
        next_section, deleted = sync_state_section(
            section,
            {
                **prev_section,
                "last_successful_sync_at": options.sync_started_at,
            },
            snapshot.managed_pages[section],
            prune=options.prune,
        )
        next_state["managed"][section] = next_section
        deleted_paths.extend(deleted)

    save_state(next_state)
    return deleted_paths


def run_fetch(options: RunOptions):
    state = load_state()
    snapshot = query_snapshot_v2(options, state)
    relation_lookup = build_lookup(snapshot.managed_pages)

    # write mirror files
    diary_counts = fetch_diary(
        snapshot.diary_pages,
        options.overwrite,
        lookup=relation_lookup,
        link_context=snapshot.link_context,
    )

    print()

    para_counts = fetch_para(
        snapshot.para_pages,
        options.overwrite,
        snapshot.managed_pages,
        link_context=snapshot.link_context,
    )

    remove_legacy_index()
    deleted_paths = sync_mirror_state_v2(snapshot, state, options, diary_counts, para_counts)
    append_fetch_log(snapshot, options.mode, diary_counts, deleted_paths)
    print_summary(diary_counts, para_counts, deleted_paths, options.prune)


def main():
    args = parse_args()
    options = build_run_options_v2(args)
    print_run_header(options)
    run_fetch(options)


if __name__ == "__main__":
    main()
