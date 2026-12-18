from __future__ import annotations

from notion_mirror.models import AppConfig, SectionSpec
from notion_mirror.renderers.areas import render_area
from notion_mirror.renderers.books import render_book
from notion_mirror.renderers.daily import render_daily
from notion_mirror.renderers.diary import render_diary
from notion_mirror.renderers.diarybooks import render_diarybook
from notion_mirror.renderers.goals import render_goal
from notion_mirror.renderers.notes import render_note
from notion_mirror.renderers.projects import render_project
from notion_mirror.renderers.routines import render_routine
from notion_mirror.renderers.tasks import render_task


def build_section_specs(config: AppConfig) -> dict[str, SectionSpec]:
    specs = {
        "diary": SectionSpec(
            key="diary",
            label="일기",
            data_source_id=config.diary_data_source_id,
            output_dir="diary",
            renderer=render_diary,
            sort_by_date=True,
            group="diary",
        ),
        "diarybooks": SectionSpec(
            key="diarybooks",
            label="일기장",
            data_source_id=config.data_source_ids["diarybooks"],
            output_dir="diarybooks",
            renderer=render_diarybook,
        ),
        "areas": SectionSpec(
            key="areas",
            label="영역·자원",
            data_source_id=config.data_source_ids["areas"],
            output_dir="areas",
            renderer=render_area,
        ),
        "goals": SectionSpec(
            key="goals",
            label="목표",
            data_source_id=config.data_source_ids["goals"],
            output_dir="goals",
            renderer=render_goal,
        ),
        "projects": SectionSpec(
            key="projects",
            label="프로젝트",
            data_source_id=config.data_source_ids["projects"],
            output_dir="projects",
            renderer=render_project,
        ),
        "tasks": SectionSpec(
            key="tasks",
            label="할일",
            data_source_id=config.data_source_ids["tasks"],
            output_dir="tasks",
            renderer=render_task,
        ),
        "notes": SectionSpec(
            key="notes",
            label="노트",
            data_source_id=config.data_source_ids["notes"],
            output_dir="notes",
            renderer=render_note,
        ),
        "books": SectionSpec(
            key="books",
            label="책",
            data_source_id=config.data_source_ids["books"],
            output_dir="books",
            renderer=render_book,
        ),
    }
    if "routines" in config.data_source_ids:
        specs["routines"] = SectionSpec(
            key="routines",
            label="루틴",
            data_source_id=config.data_source_ids["routines"],
            output_dir="routines",
            renderer=render_routine,
        )
    if "daily" in config.data_source_ids:
        specs["daily"] = SectionSpec(
            key="daily",
            label="일별 요약",
            data_source_id=config.data_source_ids["daily"],
            output_dir="daily",
            renderer=render_daily,
            sort_by_date=True,
        )
    return specs


def managed_sections(specs: dict[str, SectionSpec]) -> list[str]:
    return list(specs.keys())


def para_section_specs(specs: dict[str, SectionSpec]) -> list[SectionSpec]:
    return [spec for spec in specs.values() if spec.group == "para"]
