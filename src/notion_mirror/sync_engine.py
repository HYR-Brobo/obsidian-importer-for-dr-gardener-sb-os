from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
import time
from concurrent.futures import ThreadPoolExecutor

from notion_mirror import messages
from notion_mirror.link_index import build_link_context, get_page_id, normalize_notion_page_id
from notion_mirror.models import MirrorCounts, MirrorSnapshot, RunOptions, SectionSpec, StatePageMap
from notion_mirror.notion_client import NotionClient, is_live_page
from notion_mirror.state_store import StateStore

SYNC_OVERLAP_SECONDS = 600
SYNC_SETTLE_ATTEMPTS = 3
SYNC_SETTLE_DELAY_SECONDS = 2.0


def to_iso_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso_datetime(value: str | None) -> datetime | None:
    if not isinstance(value, str) or not value:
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


class SyncEngine:
    def __init__(
        self,
        notion_client: NotionClient,
        state_store: StateStore,
        specs: dict[str, SectionSpec],
        concurrency: int = 4,
    ) -> None:
        self.notion_client = notion_client
        self.state_store = state_store
        self.concurrency = concurrency
        self.specs = specs
        self.sections = list(specs.keys())
        self.para_specs = [spec for spec in specs.values() if spec.group == "para"]

    def build_incremental_filter(self, start_time: str, end_time: str) -> dict:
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

    def get_section_cursor(
        self,
        section: str,
        section_state: dict,
        minimum_window_start: str | None = None,
    ) -> str | None:
        parsed_window = parse_iso_datetime(minimum_window_start)
        if parsed_window is not None:
            return to_iso_z(parsed_window)

        raw_cursor = section_state.get("last_successful_sync_at")
        parsed_cursor = parse_iso_datetime(raw_cursor)
        if parsed_cursor is not None:
            return to_iso_z(parsed_cursor - timedelta(seconds=SYNC_OVERLAP_SECONDS))

        local_cursor = self.state_store.get_latest_local_managed_timestamp(section)
        if local_cursor is not None:
            return to_iso_z(local_cursor - timedelta(seconds=SYNC_OVERLAP_SECONDS))

        return None

    def collect_retired_page_ids(self, pages: list[dict]) -> list[str]:
        return [
            normalize_notion_page_id(page.get("id", "")) or page.get("id", "")
            for page in pages
            if not is_live_page(page)
        ]

    def build_render_targets(
        self,
        changed_pages: dict[str, list[dict]],
        fetched_referrers: dict[str, list[dict]],
    ) -> dict[str, list[dict]]:
        targets: dict[str, list[dict]] = {section: [] for section in self.sections}
        seen_ids_by_section: dict[str, set[str]] = {section: set() for section in self.sections}

        for source in (changed_pages, fetched_referrers):
            for section, pages in source.items():
                for page in pages:
                    page_id = get_page_id(page)
                    if not page_id or page_id in seen_ids_by_section[section]:
                        continue
                    seen_ids_by_section[section].add(page_id)
                    targets[section].append(page)

        return targets

    def fetch_pages_by_id(
        self,
        page_ids: set[str],
        page_catalog: dict[str, dict],
    ) -> dict[str, list[dict]]:
        fetched: dict[str, list[dict]] = {section: [] for section in self.sections}
        ids = [pid for pid in sorted(page_ids) if page_catalog.get(pid, {}).get("section") in fetched]
        with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
            mapper = pool.map if self.concurrency > 1 and len(ids) > 1 else map
            getter = getattr(self.notion_client, "get_page_or_none", self.notion_client.get_page)
            for pid, page in zip(ids, mapper(getter, ids)):
                if page and is_live_page(page):
                    fetched[page_catalog[pid]["section"]].append(page)
        return fetched

    def query_section_pages(
        self,
        spec: SectionSpec,
        options: RunOptions,
        section_state: dict,
        *, settle: bool = False,
    ) -> tuple[list[dict], list[str], StatePageMap]:
        minimum_window_start = None
        if options.incremental and options.window_days is not None:
            sync_started = parse_iso_datetime(options.sync_started_at) or datetime.now(timezone.utc)
            minimum_window_start = to_iso_z(sync_started - timedelta(days=options.window_days))
        cursor = (
            self.get_section_cursor(spec.key, section_state, minimum_window_start)
            if options.incremental
            else None
        )
        if settle:
            started = parse_iso_datetime(options.sync_started_at)
            if started:
                floor = started - timedelta(seconds=SYNC_OVERLAP_SECONDS)
                cursor = to_iso_z(max(parse_iso_datetime(cursor) or floor, floor))
        sorts = [{"property": "날짜", "direction": "descending"}] if spec.sort_by_date else None
        if cursor:
            live_pages = self.notion_client.query_data_source_filtered(
                spec.data_source_id,
                filter_obj=self.build_incremental_filter(cursor, options.sync_started_at),
                sorts=sorts,
                label=spec.label,
                limit=options.limit,
                in_trash=False,
            )
            retired_page_ids: list[str] = []
            if options.limit is None and options.prune:
                trashed_pages = self.notion_client.query_data_source_filtered(
                    spec.data_source_id,
                    filter_obj=self.build_incremental_filter(cursor, options.sync_started_at),
                    sorts=sorts,
                    label=f"{spec.label} trash",
                    in_trash=True,
                    live_only=False,
                )
                retired_page_ids = self.collect_retired_page_ids(trashed_pages)
        else:
            live_pages = self.notion_client.query_data_source(
                spec.data_source_id,
                sort_by_date=spec.sort_by_date,
                label=spec.label,
                limit=options.limit,
            )
            retired_page_ids = []
        changed_pages = self.state_store.build_managed_pages(spec.key, live_pages)
        return live_pages, retired_page_ids, changed_pages

    def should_run_settle_passes(self, options: RunOptions) -> bool:
        return options.incremental and options.limit is None and SYNC_SETTLE_ATTEMPTS > 1

    def merge_incremental_section_results(
        self,
        pages: list[dict],
        retired_page_ids: list[str],
        new_pages: list[dict],
        new_retired_page_ids: list[str],
    ) -> tuple[list[dict], list[str]]:
        live_by_id: dict[str, dict] = {}
        for page in pages:
            page_id = get_page_id(page)
            if page_id:
                live_by_id[page_id] = page

        retired_ids = set(retired_page_ids)

        for page in new_pages:
            page_id = get_page_id(page)
            if not page_id:
                continue
            live_by_id[page_id] = page
            retired_ids.discard(page_id)

        for page_id in new_retired_page_ids:
            retired_ids.add(page_id)
            live_by_id.pop(page_id, None)

        return list(live_by_id.values()), sorted(retired_ids)

    def run_incremental_settle_passes(
        self,
        options: RunOptions,
        state: dict,
        queried_pages: dict[str, list[dict]],
        retired_page_ids: dict[str, list[str]],
    ) -> tuple[dict[str, list[dict]], dict[str, list[str]]]:
        settled_pages = {section: list(queried_pages.get(section, [])) for section in self.sections}
        settled_retired = {
            section: list(retired_page_ids.get(section, []))
            for section in self.sections
        }

        for _attempt in range(1, SYNC_SETTLE_ATTEMPTS):
            time.sleep(SYNC_SETTLE_DELAY_SECONDS)
            for section in self.sections:
                spec = self.specs[section]
                section_state = state["managed"].get(
                    section,
                    self.state_store.make_state_section(),
                )
                retry_pages, retry_retired, _retry_changed = self.query_section_pages(
                    spec,
                    options,
                    section_state,
                    settle=True,
                )
                merged_pages, merged_retired = self.merge_incremental_section_results(
                    settled_pages.get(section, []),
                    settled_retired.get(section, []),
                    retry_pages,
                    retry_retired,
                )
                settled_pages[section] = merged_pages
                settled_retired[section] = merged_retired

        return settled_pages, settled_retired

    def query_diary_snapshot(
        self,
        options: RunOptions,
        section_state: dict,
    ) -> tuple[list[dict], list[str], StatePageMap]:
        suffix = messages.QUERY_LIMIT_SUFFIX.format(limit=options.limit) if options.limit else ""
        print(messages.QUERY_DIARY + suffix)
        spec = self.specs["diary"]
        pages, retired_page_ids, changed_pages = self.query_section_pages(
            spec,
            options,
            section_state,
        )
        if options.prune:
            print(
                messages.QUERY_FOUND_WITH_DELETE.format(
                    count=len(pages),
                    retired_count=len(retired_page_ids),
                )
            )
        else:
            print(messages.QUERY_FOUND.format(count=len(pages)))
        return pages, retired_page_ids, changed_pages

    def query_para_snapshot(
        self,
        options: RunOptions,
        state: dict,
    ) -> tuple[dict[str, list[dict]], dict[str, list[str]], dict[str, StatePageMap]]:
        suffix = messages.QUERY_DB_LIMIT_SUFFIX.format(limit=options.limit) if options.limit else ""
        print(messages.QUERY_PARA + suffix)
        all_pages: dict[str, list[dict]] = {}
        retired_page_ids: dict[str, list[str]] = {}
        changed_pages: dict[str, StatePageMap] = {}
        for spec in self.para_specs:
            print(f"  {spec.label}...", end=" ", flush=True)
            pages, retired_ids, section_changed = self.query_section_pages(
                spec,
                options,
                state["managed"].get(spec.key, self.state_store.make_state_section()),
            )
            all_pages[spec.key] = pages
            retired_page_ids[spec.key] = retired_ids
            changed_pages[spec.key] = section_changed
            if options.prune:
                print(
                    messages.QUERY_SECTION_TOTAL_WITH_DELETE.format(
                        count=len(pages),
                        retired_count=len(retired_ids),
                    )
                )
            else:
                print(messages.QUERY_SECTION_TOTAL.format(count=len(pages)))
        return all_pages, retired_page_ids, changed_pages

    def merge_snapshot_section(
        self,
        section_state: dict,
        changed_pages: StatePageMap,
        retired_page_ids: list[str],
        incremental: bool,
    ) -> StatePageMap:
        if not incremental:
            return changed_pages

        return self.state_store.merge_managed_pages(
            section_state.get("pages", {}),
            changed_pages,
            retired_page_ids,
        )

    def query_snapshot(self, options: RunOptions, state: dict) -> MirrorSnapshot:
        previous_managed_pages = {
            section: {
                page_id: self.state_store.normalize_state_page_entry(section, page_id, entry)
                for page_id, entry in state["managed"].get(
                    section,
                    self.state_store.make_state_section(),
                ).get("pages", {}).items()
            }
            for section in self.sections
        }

        diary_pages, diary_retired, _diary_changed = self.query_diary_snapshot(
            options,
            state["managed"].get("diary", self.state_store.make_state_section()),
        )

        print()

        para_pages, para_retired, _para_changed = self.query_para_snapshot(options, state)
        retired_page_ids = {"diary": diary_retired, **para_retired}

        queried_pages = {"diary": diary_pages, **para_pages}

        if self.should_run_settle_passes(options):
            queried_pages, retired_page_ids = self.run_incremental_settle_passes(
                options,
                state,
                queried_pages,
                retired_page_ids,
            )

        queried_changed_pages = {
            section: self.state_store.build_managed_pages(section, queried_pages.get(section, []))
            for section in self.sections
        }

        forced = set()
        render_pages = queried_pages
        managed_pages: dict[str, StatePageMap] = {}

        if options.incremental:
            changed_or_retired_ids: set[str] = set()
            for section in self.sections:
                changed_or_retired_ids.update(queried_changed_pages.get(section, {}).keys())
                changed_or_retired_ids.update(retired_page_ids.get(section, []))

            reverse_refs = self.state_store.build_reverse_reference_index(previous_managed_pages)
            page_catalog = self.state_store.build_page_catalog(previous_managed_pages)
            referrer_page_ids: set[str] = set()
            for page_id in changed_or_retired_ids:
                referrer_page_ids.update(reverse_refs.get(page_id, set()))

            already_queried_ids = {
                get_page_id(page)
                for section in self.sections
                for page in queried_pages.get(section, [])
            }
            forced = referrer_page_ids.copy()
            referrer_page_ids -= already_queried_ids

            if referrer_page_ids:
                print(messages.QUERY_REFERRERS.format(count=len(referrer_page_ids)), flush=True)

            fetched_referrers = self.fetch_pages_by_id(referrer_page_ids, page_catalog)
            render_pages = self.build_render_targets(queried_pages, fetched_referrers)

            for section in self.sections:
                managed_pages[section] = self.state_store.merge_managed_pages(
                    previous_managed_pages.get(section, {}),
                    self.state_store.build_managed_pages(section, render_pages.get(section, [])),
                    retired_page_ids.get(section, []),
                )
        else:
            for section in self.sections:
                managed_pages[section] = self.merge_snapshot_section(
                    state["managed"].get(section, self.state_store.make_state_section()),
                    queried_changed_pages.get(section, {}),
                    retired_page_ids.get(section, []),
                    options.incremental,
                )

        link_context = build_link_context(self.state_store.paths, managed_pages)

        print()
        return MirrorSnapshot(
            referrer_ids=forced,
            diary_pages=render_pages["diary"],
            para_pages={spec.key: render_pages[spec.key] for spec in self.para_specs},
            link_context=link_context,
            managed_pages=managed_pages,
            retired_page_ids=retired_page_ids,
        )

    def sync_mirror_state(
        self,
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
            print(f"\n{messages.STATE_SKIP_ON_ERROR}", file=sys.stderr)
            return deleted_paths

        next_state = self.state_store.empty_state()
        next_state["last_run"] = options.sync_started_at
        prune_plan: dict[str, tuple[list[str], set[str]]] = {}

        for section in self.sections:
            prev_section = state["managed"].get(section, self.state_store.make_state_section())
            next_section, stale_paths, current_paths = self.state_store.prepare_state_section(
                section,
                {
                    **prev_section,
                    "last_successful_sync_at": options.sync_started_at,
                },
                snapshot.managed_pages[section],
            )
            next_state["managed"][section] = next_section
            prune_plan[section] = (stale_paths, current_paths)

        self.state_store.save_state(next_state)

        if not options.prune:
            return deleted_paths

        final_state = self.state_store.empty_state()
        final_state["last_run"] = next_state["last_run"]
        for section in self.sections:
            section_state = next_state["managed"][section]
            stale_paths, current_paths = prune_plan[section]
            remaining_stale = set(stale_paths)
            for rel_path in stale_paths:
                if self.state_store.delete_managed_file(rel_path):
                    deleted_paths.append(rel_path)
                    remaining_stale.discard(rel_path)
            final_state["managed"][section] = self.state_store.make_state_section(
                pages=section_state.get("pages", {}),
                known_paths=sorted(current_paths | remaining_stale),
                last_successful_sync_at=section_state.get("last_successful_sync_at"),
            )

        self.state_store.save_state(final_state)
        return deleted_paths

    def targeted_pages(self, ids, managed, result):
        from uuid import UUID
        from notion_mirror.notion_client import is_live_page

        sources = {spec.data_source_id.replace("-", "").lower(): key
                   for key, spec in self.specs.items()}
        catalog = self.state_store.build_page_catalog(managed)
        reverse = self.state_store.build_reverse_reference_index(managed)
        pending = list(dict.fromkeys(UUID(value).hex for value in ids))
        roots = set(pending)
        seen = set(pending)
        for pid in pending:
            page = self.notion_client.get_page_or_none(pid)
            old = catalog.get(pid)
            live = page is not None and is_live_page(page)
            parent = (page.get("parent") or {}) if live else {}
            source = (parent.get("data_source_id") or "").replace("-", "").lower()
            section = sources.get(source) if source else (old or {}).get("section")
            if not section:
                result.skipped_page_ids.append(pid)
                continue
            if pid in roots or not live or not old or old["path"] != self.state_store.build_output_relpath(section, page):
                for ref in sorted(reverse.get(pid, set()) - seen):
                    pending.append(ref)
                    seen.add(ref)
            yield pid, section, page if live else None, old
