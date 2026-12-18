from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

Page = dict[str, Any]
PageList = list[Page]
PageMap = dict[str, PageList]
MirrorCounts = dict[str, int]
RelationLookup = dict[str, dict[str, str]]
StatePageEntry = dict[str, str | list[str]]
StatePageMap = dict[str, StatePageEntry]
PropertyNames = str | tuple[str, ...] | list[str]

BlockChildrenProvider = Callable[[str], list[dict]]
RelationPropertyProvider = Callable[[str, str], list[dict]]
PageTitleProvider = Callable[[str], str]
SectionRenderer = Callable[[Page, "RenderContext"], "RenderedPage"]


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
    window_days: int | None
    show_prune_notice: bool = False


@dataclass(frozen=True)
class LinkContext:
    local_by_page_id: dict[str, str]
    notes_by_slug: dict[str, list[str]]
    future_by_page_id: dict[str, str]


@dataclass(frozen=True)
class RenderContext:
    lookup: RelationLookup
    link_context: LinkContext
    block_children_provider: BlockChildrenProvider
    relation_property_provider: RelationPropertyProvider
    page_title_provider: PageTitleProvider | None = None


@dataclass(frozen=True)
class RenderedPage:
    filename: str
    content: str
    outgoing_refs: tuple[str, ...]


@dataclass(frozen=True)
class MirrorSnapshot:
    diary_pages: PageList
    para_pages: PageMap
    link_context: LinkContext
    managed_pages: dict[str, StatePageMap]
    retired_page_ids: dict[str, list[str]]
    referrer_ids: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class SectionSpec:
    key: str
    label: str
    data_source_id: str
    output_dir: str
    renderer: SectionRenderer
    sort_by_date: bool = False
    group: str = "para"


@dataclass(frozen=True)
class AppConfig:
    project_root: Path
    env_file: Path
    env_local_file: Path
    raw_vault: str
    notion_api_key: str
    diary_data_source_id: str
    data_source_ids: dict[str, str]
    paths: MirrorPaths
    concurrency: int = 4
    rate_limit_rps: float = 2.8
    checkpoint_interval: int = 50


@dataclass
class TargetedSyncResult:
    updated_paths: list[str]
    deleted_paths: list[str]
    skipped_page_ids: list[str]
    errors: int
