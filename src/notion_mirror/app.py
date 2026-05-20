from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

from notion_mirror import messages
from notion_mirror.cli_surface import build_run_options, parse_args, print_run_header, print_summary
from notion_mirror.config import load_config
from notion_mirror.link_index import get_page_id
from notion_mirror.models import MirrorCounts, MirrorSnapshot, RenderContext, RunOptions, SectionSpec
from notion_mirror.notion_client import NotionClient
from notion_mirror.renderers.common import get_date, get_title
from notion_mirror.section_specs import build_section_specs, para_section_specs
from notion_mirror.state_store import StateStore
from notion_mirror.sync_engine import SyncEngine
from notion_mirror.writer import append_log, build_filename, make_counts, remove_legacy_index, write_mirror_file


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


def write_diary_pages(
    config,
    state_store: StateStore,
    snapshot: MirrorSnapshot,
    context: RenderContext,
    overwrite: bool,
    spec: SectionSpec,
) -> MirrorCounts:
    config.paths.diary_dir.mkdir(parents=True, exist_ok=True)
    counts = make_counts()
    for page in snapshot.diary_pages:
        title = get_title(page)
        date = get_date(page["properties"], "날짜")
        filename = build_filename(title, get_page_id(page), date)

        if not overwrite and (config.paths.diary_dir / filename).exists():
            counts["skipped"] += 1
            continue

        print(messages.SAVE_FILENAME.format(filename=filename))
        try:
            rendered = spec.renderer(page, context)
            write_mirror_file(
                config.paths.diary_dir / rendered.filename,
                rendered.content,
                overwrite,
                counts,
            )
            snapshot.managed_pages["diary"][get_page_id(page)] = state_store.build_state_page_entry(
                "diary",
                page,
                outgoing_refs=rendered.outgoing_refs,
            )
        except Exception as exc:
            counts["errors"] += 1
            print(messages.SAVE_ERROR.format(error=exc), file=sys.stderr)

    if counts["skipped"]:
        print(messages.SAVE_SKIPPED.format(count=counts["skipped"]))

    return counts


def write_para_pages(
    config,
    state_store: StateStore,
    snapshot: MirrorSnapshot,
    context: RenderContext,
    overwrite: bool,
    specs: list[SectionSpec],
) -> MirrorCounts:
    for spec in specs:
        (config.paths.mirror / spec.output_dir).mkdir(parents=True, exist_ok=True)

    counts = make_counts()
    for spec in specs:
        pages = snapshot.para_pages[spec.key]
        total = len(pages)
        print(messages.SAVE_SECTION.format(label=spec.label, total=total), flush=True)
        for index, page in enumerate(pages, 1):
            try:
                rendered = spec.renderer(page, context)
                out_path = config.paths.mirror / spec.output_dir / rendered.filename
                write_mirror_file(out_path, rendered.content, overwrite, counts)
                snapshot.managed_pages[spec.key][get_page_id(page)] = state_store.build_state_page_entry(
                    spec.key,
                    page,
                    outgoing_refs=rendered.outgoing_refs,
                )
            except Exception as exc:
                counts["errors"] += 1
                print(
                    messages.SAVE_SECTION_ERROR.format(
                        section=spec.key,
                        title=get_title(page),
                        error=exc,
                    ),
                    file=sys.stderr,
                )
            if index % 100 == 0 or index == total:
                print(messages.SAVE_PROGRESS.format(current=index, total=total), flush=True)

    return counts


def run_fetch(options: RunOptions) -> None:
    config = load_config()
    specs = build_section_specs(config)
    para_specs = para_section_specs(specs)
    state_store = StateStore(config.paths, list(specs.keys()))
    notion_client = NotionClient(config.notion_api_key)
    sync_engine = SyncEngine(notion_client, state_store, specs)

    print_run_header(options, config)
    state = state_store.load_state()
    snapshot = sync_engine.query_snapshot(options, state)
    render_context = RenderContext(
        lookup=build_lookup(snapshot.managed_pages),
        link_context=snapshot.link_context,
        block_children_provider=notion_client.get_blocks,
        relation_property_provider=notion_client.get_relation_property_items,
        markdown_provider=notion_client.get_page_markdown,
    )

    diary_counts = write_diary_pages(
        config,
        state_store,
        snapshot,
        render_context,
        options.overwrite,
        specs["diary"],
    )

    print()

    para_counts = write_para_pages(
        config,
        state_store,
        snapshot,
        render_context,
        options.overwrite,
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
    options = build_run_options(args)
    run_fetch(options)
