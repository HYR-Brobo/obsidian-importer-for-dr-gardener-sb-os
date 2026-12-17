from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

from notion_mirror.link_index import extract_frontmatter_page_id, get_page_id, normalize_reference_ids, read_text_head
from notion_mirror.models import MirrorPaths, Page, StatePageEntry, StatePageMap
from notion_mirror.renderers.common import get_date, get_title
from notion_mirror.writer import build_filename


class StateStore:
    def __init__(self, paths: MirrorPaths, sections: list[str]) -> None:
        self.paths = paths
        self.sections = sections

    def normalize_state_page_entry(
        self,
        section: str,
        page_id: str,
        entry: dict,
    ) -> StatePageEntry:
        return {
            "page_id": page_id,
            "section": entry.get("section", section) or section,
            "path": entry.get("path", ""),
            "title": entry.get("title", ""),
            "last_edited_time": entry.get("last_edited_time", ""),
            "notion_url": entry.get("notion_url", ""),
            "outgoing_refs": normalize_reference_ids(entry.get("outgoing_refs", [])),
        }

    def make_state_section(
        self,
        pages: dict | None = None,
        known_paths: list[str] | None = None,
        last_successful_sync_at: str | None = None,
    ) -> dict:
        return {
            "pages": pages or {},
            "known_paths": known_paths or [],
            "last_successful_sync_at": last_successful_sync_at,
        }

    def empty_state(self) -> dict:
        return {
            "last_run": None,
            "managed": {section: self.make_state_section() for section in self.sections},
        }

    def load_state(self, *, preserve_cursors=False) -> dict:
        state = self.empty_state()
        if not self.paths.state_file.exists():
            return state

        try:
            raw = json.loads(self.paths.state_file.read_text(encoding="utf-8"))
        except Exception:
            return state

        state["last_run"] = raw.get("last_run")
        managed = raw.get("managed", {})
        for section in self.sections:
            section_raw = managed.get(section, {})
            raw_pages = section_raw.get("pages", {}) or {}
            pages = {
                page_id: self.normalize_state_page_entry(section, page_id, entry)
                for page_id, entry in raw_pages.items()
            }
            has_existing_section_state = section in managed
            state["managed"][section] = self.make_state_section(
                pages=pages,
                known_paths=section_raw.get("known_paths", []),
                last_successful_sync_at=(
                    section_raw.get("last_successful_sync_at") if preserve_cursors else
                    section_raw.get("last_successful_sync_at") or raw.get("last_run")
                    if has_existing_section_state
                    else None
                ),
            )
        return state

    def save_state(self, state: dict) -> None:
        temporary = self.paths.state_file.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(state, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        temporary.replace(self.paths.state_file)

    def is_within_mirror(self, path: Path) -> bool:
        mirror_root = self.paths.mirror.resolve(strict=False)
        resolved = path.resolve(strict=False)
        return resolved == mirror_root or mirror_root in resolved.parents

    def delete_managed_file(self, rel_path: str) -> bool:
        target = self.paths.mirror / Path(rel_path)
        if not self.is_within_mirror(target):
            return False
        if target.exists() and target.is_file():
            target.unlink()
            return True
        return False

    def build_output_relpath(self, section: str, page: Page) -> str:
        title = get_title(page)
        page_id = get_page_id(page)
        date = get_date(page["properties"], "날짜") if section in {"diary", "tasks"} else ""
        return f"{section}/{build_filename(title, page_id, date)}"

    def build_state_page_entry(
        self,
        section: str,
        page: Page,
        *,
        outgoing_refs: list[str] | set[str] | tuple[str, ...] | None = None,
    ) -> StatePageEntry:
        page_id = get_page_id(page)
        return {
            "page_id": page_id,
            "section": section,
            "path": self.build_output_relpath(section, page),
            "title": get_title(page),
            "last_edited_time": page.get("last_edited_time", ""),
            "notion_url": page.get("url", ""),
            "outgoing_refs": normalize_reference_ids(outgoing_refs or []),
        }

    def build_managed_pages(self, section: str, pages: list[Page]) -> StatePageMap:
        return {
            entry["page_id"]: entry
            for page in pages
            if (entry := self.build_state_page_entry(section, page)).get("page_id")
        }

    def build_page_catalog(self, managed_pages: dict[str, StatePageMap]) -> dict[str, dict]:
        catalog: dict[str, dict] = {}
        for section, pages in managed_pages.items():
            for page_id, entry in pages.items():
                catalog[page_id] = self.normalize_state_page_entry(section, page_id, entry)
        return catalog

    def build_reverse_reference_index(
        self,
        managed_pages: dict[str, StatePageMap],
    ) -> dict[str, set[str]]:
        reverse_refs: dict[str, set[str]] = {}
        for page_id, entry in self.build_page_catalog(managed_pages).items():
            for target_id in normalize_reference_ids(entry.get("outgoing_refs", [])):
                reverse_refs.setdefault(target_id, set()).add(page_id)
        return reverse_refs

    def merge_managed_pages(
        self,
        prev_pages: StatePageMap,
        changed_pages: StatePageMap,
        retired_page_ids: list[str],
    ) -> StatePageMap:
        merged = {
            page_id: self.normalize_state_page_entry(
                (entry.get("section") or "") if isinstance(entry, dict) else "",
                page_id,
                entry,
            )
            for page_id, entry in prev_pages.items()
        }
        for page_id, entry in changed_pages.items():
            section = entry.get("section", "") if isinstance(entry, dict) else ""
            merged[page_id] = self.normalize_state_page_entry(section, page_id, entry)
        for page_id in retired_page_ids:
            merged.pop(page_id, None)
        return merged

    def is_managed_markdown_file(self, path: Path) -> bool:
        if not path.is_file() or path.suffix.lower() != ".md":
            return False
        try:
            head = read_text_head(path, 2048)
        except Exception:
            return False
        return extract_frontmatter_page_id(head) is not None

    def discover_local_managed_paths(self, section: str) -> list[str]:
        section_dir = self.paths.mirror / section
        if not section_dir.exists():
            return []
        return sorted(
            file.relative_to(self.paths.mirror).as_posix()
            for file in section_dir.glob("*.md")
            if self.is_managed_markdown_file(file)
        )

    def get_latest_local_managed_timestamp(self, section: str) -> datetime | None:
        latest: datetime | None = None
        for rel_path in self.discover_local_managed_paths(section):
            target = self.paths.mirror / Path(rel_path)
            try:
                modified_at = datetime.fromtimestamp(target.stat().st_mtime, tz=timezone.utc)
            except OSError:
                continue
            if latest is None or modified_at > latest:
                latest = modified_at
        return latest

    def prepare_state_section(
        self,
        section: str,
        prev_section: dict,
        current_pages: StatePageMap,
    ) -> tuple[dict, list[str], set[str]]:
        prev_known = set(prev_section.get("known_paths", []))
        if not prev_known and not prev_section.get("pages"):
            prev_known = set(self.discover_local_managed_paths(section))
        current_paths = {page["path"] for page in current_pages.values() if page.get("path")}
        known_paths = prev_known | current_paths

        next_section = self.make_state_section(
            pages=current_pages,
            known_paths=sorted(known_paths),
            last_successful_sync_at=prev_section.get("last_successful_sync_at"),
        )
        return next_section, sorted(known_paths - current_paths), current_paths
