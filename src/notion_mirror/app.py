from __future__ import annotations

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from notion_mirror import messages
from notion_mirror.locking import exclusive
from notion_mirror.models import TargetedSyncResult
from notion_mirror.link_index import build_link_context
from notion_mirror.cli_surface import build_run_options, parse_args, print_run_header, print_summary
from notion_mirror.config import load_config
from notion_mirror.link_index import get_page_id
from notion_mirror.models import MirrorCounts, MirrorSnapshot, RenderContext, RunOptions, SectionSpec
from notion_mirror.notion_client import NotionClient
from notion_mirror.section_specs import build_section_specs, para_section_specs
from notion_mirror.state_store import StateStore
from notion_mirror.sync_engine import SyncEngine
from notion_mirror.writer import append_log, make_counts, remove_legacy_index, write_mirror_file


def build_lookup(managed_pages: dict[str, dict[str, dict[str, object]]]) -> dict[str, dict[str, str]]:
    lookup: dict[str, dict[str, str]] = {}
    for pages in managed_pages.values():
        for page_id, entry in pages.items():
            path = entry.get("path", "")
            if not path:
                continue
            target = (Path("mirror") / Path(str(path))).with_suffix("").as_posix()
            lookup[page_id] = {"title": str(entry.get("title", "")), "target": target}
    return lookup


def append_fetch_log(
    config,
    para_specs: list[SectionSpec],
    snapshot: MirrorSnapshot,
    mode: str,
    diary_counts: MirrorCounts,
    retired_count: int,
    deleted_paths: list[str],
) -> None:
    today = datetime.now().strftime("%Y-%m-%d")
    log_lines = [f"\n## [{today}] {messages.FETCH_LOG_TITLE} | {mode}\n"]
    log_lines.append(f"- 일기: {diary_counts['written']}개 처리\n")
    for spec in para_specs:
        log_lines.append(f"- {spec.label}: {len(snapshot.para_pages[spec.key])}개\n")
    if retired_count:
        log_lines.append(f"- 삭제 감지: {retired_count}개\n")
    if deleted_paths:
        log_lines.append(f"- 삭제 동기화: {len(deleted_paths)}개 삭제\n")
        for rel_path in deleted_paths:
            log_lines.append(f"  - {rel_path}\n")
    append_log(config.paths.log_file, log_lines)


def _checkpoint(store, state, section, entries):
    current = state["managed"].setdefault(section, store.make_state_section())
    known = set(current["known_paths"])
    for pid, entry in entries.items():
        old_path = current["pages"].get(pid, {}).get("path")
        if old_path:
            known.add(old_path)
        known.add(entry["path"])
    current["pages"].update(entries)
    current["known_paths"] = sorted(known)
    store.save_state(state)


def _write_sections(config, store, snapshot, context, options, state, specs):
    counts = make_counts()
    started = time.monotonic()
    size = config.checkpoint_interval
    completed = 0
    with ThreadPoolExecutor(max_workers=config.concurrency) as pool:
        for spec in specs:
            section = spec.key
            diary = section == "diary"
            directory = config.paths.diary_dir if diary else config.paths.mirror / spec.output_dir
            directory.mkdir(parents=True, exist_ok=True)
            pages = snapshot.diary_pages if diary else snapshot.para_pages[section]
            previous = state["managed"].get(section, {}).get("pages", {})
            managed = snapshot.managed_pages[section]
            for start in range(0, len(pages), size):
                batch = pages[start:start + size]
                pending = []
                for page in batch:
                    pid = get_page_id(page)
                    old = previous.get(pid)
                    if (options.incremental and options.limit is None
                            and pid not in snapshot.referrer_ids and old
                            and old.get("last_edited_time")
                            and old["last_edited_time"] == page.get("last_edited_time")
                            and old.get("path") == store.build_output_relpath(section, page)
                            and (config.paths.mirror / old["path"]).is_file()):
                        managed[pid] = old
                        counts["skipped"] += 1
                        continue
                    pending.append((pid, page, pool.submit(spec.renderer, page, context)))

                entries = {}
                for pid, page, future in pending:
                    try:
                        rendered = future.result()
                        path = directory / rendered.filename
                        entry = store.build_state_page_entry(section, page, outgoing_refs=rendered.outgoing_refs)
                        entry["path"] = path.relative_to(config.paths.mirror).as_posix()
                        if not write_mirror_file(path, rendered.content, options.overwrite, counts):
                            continue
                        managed[pid] = entries[pid] = entry
                    except Exception as exc:
                        counts["errors"] += 1
                        print(f"{section} render/write failed ({type(exc).__name__})", file=sys.stderr)

                if entries and options.limit is None:
                    _checkpoint(store, state, section, entries)
                completed += len(batch)
                elapsed = max(time.monotonic() - started, 0.001)
                print(f"{section} {start + len(batch)}/{len(pages)} cumulative "
                      f"written={counts['written']} skipped={counts['skipped']} errors={counts['errors']} "
                      f"{elapsed:.1f}s {completed / elapsed:.2f} pages/s", flush=True)
    return counts


def write_diary_pages(config, store, snapshot, context, options, state, spec):
    return _write_sections(config, store, snapshot, context, options, state, [spec])


def write_para_pages(config, store, snapshot, context, options, state, specs):
    return _write_sections(config, store, snapshot, context, options, state, specs)


def make_title_provider(notion_client: NotionClient):
    """Cached titles for related pages outside the mirror (e.g. Mood)."""
    cache: dict[str, str] = {}

    def provide(page_id: str) -> str:
        if page_id not in cache:
            try:
                page = notion_client.get_page_or_none(page_id)
            except Exception:
                page = None
            title = ""
            for prop in ((page or {}).get("properties") or {}).values():
                if prop.get("type") == "title":
                    title = "".join(part.get("plain_text", "") for part in prop.get("title", []))
                    break
            cache[page_id] = title
        return cache[page_id]

    return provide


def run_fetch(options: RunOptions) -> None:
    config = load_config()
    with exclusive(config.paths.mirror / ".sync.lock"):
        _fetch(options, config)


def _fetch(options, config):
    specs = build_section_specs(config)
    para_specs = para_section_specs(specs)
    state_store = StateStore(config.paths, list(specs.keys()))
    notion_client = NotionClient(config.notion_api_key, rate_limit_rps=getattr(config, "rate_limit_rps", 2.8))
    sync_engine = SyncEngine(notion_client, state_store, specs, config.concurrency)

    print_run_header(options, config)
    state = state_store.load_state()
    snapshot = sync_engine.query_snapshot(options, state)
    render_context = RenderContext(
        lookup=build_lookup(snapshot.managed_pages),
        link_context=snapshot.link_context,
        block_children_provider=notion_client.get_blocks,
        relation_property_provider=notion_client.get_relation_property_items,
        page_title_provider=make_title_provider(notion_client),
    )

    diary_counts = write_diary_pages(
        config,
        state_store,
        snapshot,
        render_context,
        options,
        state,
        specs["diary"],
    )

    print()

    para_counts = write_para_pages(
        config,
        state_store,
        snapshot,
        render_context,
        options,
        state,
        para_specs,
    )

    remove_legacy_index(config.paths)
    retired_count = sum(len(page_ids) for page_ids in snapshot.retired_page_ids.values())
    deleted_paths = sync_engine.sync_mirror_state(
        snapshot,
        state,
        options,
        diary_counts,
        para_counts,
    )
    append_fetch_log(
        config,
        para_specs,
        snapshot,
        options.mode,
        diary_counts,
        retired_count,
        deleted_paths,
    )
    print_summary(diary_counts, para_counts, retired_count, deleted_paths, options.prune)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    if args.page_id:
        result = run_targeted_sync(args.page_id, prune=args.prune)
        print(f"updated={len(result.updated_paths)} deleted={len(result.deleted_paths)} "
              f"skipped={len(result.skipped_page_ids)} errors={result.errors}")
        if result.errors:
            raise SystemExit(1)
        return
    options = build_run_options(args)
    run_fetch(options)


def run_targeted_sync(page_ids, prune=False) -> TargetedSyncResult:
    config = load_config()
    paths = config.paths
    specs = build_section_specs(config)
    store = StateStore(paths, list(specs))
    client = NotionClient(config.notion_api_key, rate_limit_rps=getattr(config, "rate_limit_rps", 2.8))
    engine = SyncEngine(client, store, specs)
    result = TargetedSyncResult([], [], [], 0)
    with exclusive(paths.mirror / ".sync.lock"):
        state = store.load_state(preserve_cursors=True)
        sections = state["managed"]
        future = {k: dict(v["pages"]) for k, v in sections.items()}
        changes = list(engine.targeted_pages(page_ids, future, result))
        for pid, key, page, old in changes:
            if old:
                future[old["section"]].pop(pid)
            if page:
                future[key][pid] = store.build_state_page_entry(key, page)

        links = build_link_context(paths, future)
        for pid, _, page, _ in changes:
            if not page:
                links.local_by_page_id.pop(pid, None)
        context = RenderContext(lookup=build_lookup(future), link_context=links,
                                block_children_provider=client.get_blocks,
                                relation_property_provider=client.get_relation_property_items,
                                page_title_provider=make_title_provider(client))
        # Finish network-dependent rendering before retiring any files.
        rendered = {}
        for pid, key, page, _ in changes:
            if page:
                try:
                    rendered[pid] = specs[key].renderer(page, context)
                except Exception:
                    result.errors += 1
        if result.errors:
            append_log(paths.log_file, [f"\n- targeted render errors={result.errors}\n"])
            return result

        for pid, key, page, old in changes:
            if not page and not prune:
                continue
            target = None
            if page:
                item = rendered[pid]
                entry = store.build_state_page_entry(key, page, outgoing_refs=item.outgoing_refs)
                target = paths.mirror / entry["path"]
                if not store.is_within_mirror(target):
                    raise ValueError("Unsafe mirror path")
                target.parent.mkdir(parents=True, exist_ok=True)
                write_mirror_file(target, item.content, True, make_counts())
                result.updated_paths.append(entry["path"])
            if old:
                previous = sections[old["section"]]
                previous["pages"].pop(pid)
                stale = old["path"]
                previous["known_paths"] = [v for v in previous["known_paths"] if v != stale]
                if paths.mirror / stale != target and store.delete_managed_file(stale):
                    result.deleted_paths.append(stale)
            if page:
                sections[key]["pages"][pid] = entry
                known = sections[key]["known_paths"]
                if entry["path"] not in known:
                    known.append(entry["path"])
        store.save_state(state)
        append_log(paths.log_file, [f"\n- {datetime.now():%Y-%m-%d %H:%M:%S} targeted "
                                    f"updated={len(result.updated_paths)} "
                                    f"deleted={len(result.deleted_paths)} "
                                    f"skipped={len(result.skipped_page_ids)}\n"])
    return result
