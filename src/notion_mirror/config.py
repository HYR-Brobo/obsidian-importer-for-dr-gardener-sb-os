from __future__ import annotations

import os
import re
from pathlib import Path

from dotenv import dotenv_values

from notion_mirror.models import AppConfig, MirrorPaths

PROJECT_ROOT = Path(__file__).resolve().parents[2]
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


def load_config() -> AppConfig:
    load_project_env()

    notion_api_key = require_env("NOTION_API_KEY")
    diary_data_source_id = require_env("NOTION_DIARY_DATA_SOURCE_ID")
    diarybooks_data_source_id = require_env("NOTION_DIARYBOOKS_DATA_SOURCE_ID")
    raw_vault = require_env("OBSIDIAN_VAULT")
    vault = resolve_vault_path(raw_vault)

    paths = MirrorPaths(
        vault=vault,
        mirror=vault / "mirror",
        diary_dir=vault / "mirror" / "diary",
        log_file=vault / "mirror" / "log.md",
        state_file=vault / "mirror" / ".state.json",
    )

    data_source_ids = {
        "diarybooks": diarybooks_data_source_id,
        "areas": require_env("NOTION_AREAS_DATA_SOURCE_ID"),
        "goals": require_env("NOTION_GOALS_DATA_SOURCE_ID"),
        "projects": require_env("NOTION_PROJECTS_DATA_SOURCE_ID"),
        "tasks": require_env("NOTION_TASKS_DATA_SOURCE_ID"),
        "notes": require_env("NOTION_NOTES_DATA_SOURCE_ID"),
        "books": require_env("NOTION_BOOKS_DATA_SOURCE_ID"),
    }

    return AppConfig(
        project_root=PROJECT_ROOT,
        env_file=ENV_FILE,
        env_local_file=ENV_LOCAL_FILE,
        raw_vault=raw_vault,
        notion_api_key=notion_api_key,
        diary_data_source_id=diary_data_source_id,
        data_source_ids=data_source_ids,
        paths=paths,
    )
