from __future__ import annotations

import argparse
import re
from datetime import datetime, timezone
from pathlib import Path

from notion_mirror import messages
from notion_mirror.models import AppConfig, MirrorCounts, RunOptions


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fetch.py",
        description=messages.APP_DESCRIPTION,
    )
    parser.add_argument("--all", action="store_true", help=messages.OPTION_HELP_ALL)
    parser.add_argument("--test", action="store_true", help=messages.OPTION_HELP_TEST)
    parser.add_argument("--day", action="store_true", help=messages.OPTION_HELP_DAY)
    parser.add_argument("--week", action="store_true", help=messages.OPTION_HELP_WEEK)
    parser.add_argument("--delete", dest="prune", action="store_true", help=messages.OPTION_HELP_DELETE)
    parser.add_argument("--prune", dest="prune", action="store_true", help=argparse.SUPPRESS)
    from uuid import UUID
    parser.add_argument("--page-id", action="append", type=UUID, help=messages.OPTION_HELP_PAGE)
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = build_argument_parser()
    args, extras = parser.parse_known_args(argv)

    window_flags = [args.day, args.week]
    dynamic_window_days: int | None = None
    for extra in extras:
        match = re.fullmatch(r"--(\d+)day", extra)
        if not match:
            parser.error(messages.ERROR_UNKNOWN_OPTION.format(option=extra))
        if dynamic_window_days is not None:
            parser.error(messages.ERROR_SINGLE_WINDOW_OPTION)
        dynamic_window_days = int(match.group(1))
        if dynamic_window_days <= 0:
            parser.error(messages.ERROR_DYNAMIC_WINDOW_MINIMUM)

    if sum(bool(flag) for flag in window_flags) + int(dynamic_window_days is not None) > 1:
        parser.error(messages.ERROR_WINDOW_OPTION_CONFLICT)

    if args.day:
        args.window_days = 1
    elif args.week:
        args.window_days = 7
    elif dynamic_window_days is not None:
        args.window_days = dynamic_window_days
    else:
        args.window_days = None

    if args.page_id:
        if args.all or args.test or args.window_days:
            parser.error("--page-id conflicts with full, test and window modes")
        args.page_id = [value.hex for value in args.page_id]
    return args


def build_run_options(args: argparse.Namespace) -> RunOptions:
    incremental = not args.all and not args.test
    overwrite = True
    mode = messages.MODE_INCREMENTAL if incremental else messages.MODE_FULL
    limit = 10 if args.test else None
    prune = bool(args.prune and limit is None)
    if args.test:
        mode += messages.MODE_TEST_SUFFIX.format(limit=limit)
    elif incremental:
        if args.window_days is None:
            mode += messages.MODE_INCREMENTAL_AUTO_SUFFIX
        else:
            mode += messages.MODE_INCREMENTAL_SUFFIX.format(window_days=args.window_days)
    sync_started_at = (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )
    return RunOptions(
        overwrite=overwrite,
        incremental=incremental,
        mode=mode,
        limit=limit,
        prune=prune,
        sync_started_at=sync_started_at,
        window_days=args.window_days,
        show_prune_notice=prune,
    )


def build_run_header_lines(options: RunOptions, config: AppConfig) -> list[str]:
    lines = [f"[{options.mode}]", ""]
    lines.append(messages.RUN_HEADER_SETTINGS_FILE.format(path=config.env_file))
    lines.append(messages.RUN_HEADER_VAULT_RAW.format(value=config.raw_vault))
    raw_vault_path = Path(config.raw_vault).expanduser()
    if config.paths.vault != raw_vault_path:
        lines.append(
            messages.RUN_HEADER_VAULT_REWRITTEN.format(
                raw=config.raw_vault,
                resolved=config.paths.vault,
            )
        )
        lines.append("")
    else:
        lines.append(messages.RUN_HEADER_VAULT_RESOLVED.format(value=config.paths.vault))
        lines.append("")
    if options.show_prune_notice:
        lines.append(messages.RUN_HEADER_PRUNE_NOTICE)
        lines.append("")
    return lines


def print_run_header(options: RunOptions, config: AppConfig) -> None:
    for line in build_run_header_lines(options, config):
        print(line)


def build_summary_lines(
    diary_counts: MirrorCounts,
    para_counts: MirrorCounts,
    retired_count: int,
    deleted_paths: list[str],
    prune: bool,
) -> list[str]:
    lines = ["", messages.SUMMARY_TITLE]
    lines.append(
        messages.SUMMARY_DIARY.format(
            written=diary_counts["written"],
            skipped=diary_counts["skipped"],
            errors=diary_counts["errors"],
        )
    )
    lines.append(
        messages.SUMMARY_PARA.format(
            written=para_counts["written"],
            skipped=para_counts["skipped"],
            errors=para_counts["errors"],
        )
    )
    if prune:
        if retired_count:
            lines.append(messages.SUMMARY_PRUNE_DETECTED.format(count=retired_count))
        else:
            lines.append(messages.SUMMARY_PRUNE_NONE)
        lines.append(messages.SUMMARY_PRUNE.format(count=len(deleted_paths)))
        if retired_count and not deleted_paths:
            lines.append(messages.SUMMARY_PRUNE_NO_MATCH)
        for rel_path in deleted_paths:
            lines.append(messages.SUMMARY_PRUNE_PATH.format(path=rel_path))
    return lines


def print_summary(
    diary_counts: MirrorCounts,
    para_counts: MirrorCounts,
    retired_count: int,
    deleted_paths: list[str],
    prune: bool,
) -> None:
    for line in build_summary_lines(diary_counts, para_counts, retired_count, deleted_paths, prune):
        print(line)
