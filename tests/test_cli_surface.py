import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from notion_mirror.cli_surface import (
    build_argument_parser,
    build_run_header_lines,
    build_run_options,
    parse_args,
)
from notion_mirror.models import AppConfig, MirrorPaths, RunOptions


class CliSurfaceTests(unittest.TestCase):
    def test_help_text_is_preserved(self) -> None:
        help_text = build_argument_parser().format_help()
        expected = (
            "usage: fetch.py [-h] [--all] [--test] [--day] [--week] [--delete]\n"
            "                [--page-id PAGE_ID]\n"
            "\n"
            "Notion → Obsidian mirror 복사\n"
            "\n"
            "options:\n"
            "  -h, --help         show this help message and exit\n"
            "  --all              전체 덮어쓰기\n"
            "  --test             DB별 10개만 처리\n"
            "  --day              최근 1일 변경 범위를 재검사\n"
            "  --week             최근 7일 변경 범위를 재검사\n"
            "  --delete           휴지통 조회 기반 삭제 동기화\n"
            "  --page-id PAGE_ID  Sync one page (repeatable)\n"
        )
        self.assertEqual(help_text, expected)

    def test_default_and_dynamic_window_options_are_preserved(self) -> None:
        self.assertIsNone(parse_args([]).window_days)
        self.assertEqual(parse_args(["--9day"]).window_days, 9)

    def test_delete_option_is_opt_in(self) -> None:
        self.assertFalse(build_run_options(parse_args([])).prune)
        self.assertTrue(build_run_options(parse_args(["--delete"])).prune)
        self.assertFalse(build_run_options(parse_args(["--test", "--delete"])).prune)

    def test_run_header_lines_keep_existing_korean_surface(self) -> None:
        paths = MirrorPaths(
            vault=Path("D:/vault"),
            mirror=Path("D:/vault/mirror"),
            diary_dir=Path("D:/vault/mirror/diary"),
            log_file=Path("D:/vault/mirror/log.md"),
            state_file=Path("D:/vault/mirror/.state.json"),
        )
        config = AppConfig(
            project_root=ROOT,
            env_file=ROOT / ".env",
            env_local_file=ROOT / ".env.local",
            raw_vault="/mnt/d/vault",
            notion_api_key="token",
            diary_data_source_id="diary-data-source",
            data_source_ids={},
            paths=paths,
        )
        options = RunOptions(
            overwrite=True,
            incremental=True,
            mode="증분 갱신 [최근 3일]",
            limit=None,
            prune=True,
            sync_started_at="2026-04-26T00:00:00Z",
            window_days=3,
            show_prune_notice=True,
        )

        self.assertEqual(
            build_run_header_lines(options, config),
            [
                "[증분 갱신 [최근 3일]]",
                "",
                f"설정 파일: {ROOT / '.env'}",
                "Vault 설정값: /mnt/d/vault",
                "Vault 경로 보정: /mnt/d/vault -> D:\\vault",
                "",
                "--delete 옵션으로 삭제 동기화가 활성화됩니다.",
                "",
            ],
        )

    def test_summary_lines_show_delete_detection_details(self) -> None:
        from notion_mirror.cli_surface import build_summary_lines

        self.assertEqual(
            build_summary_lines(
                {"written": 0, "skipped": 0, "errors": 0},
                {"written": 2, "skipped": 0, "errors": 0},
                0,
                [],
                True,
            ),
            [
                "",
                "완료",
                "  일기: 0개 처리, 0개 스킵, 0개 오류",
                "  참조 DB: 2개 처리, 0개 스킵, 0개 오류",
                "  삭제 감지: 0개 (휴지통 query 결과 없음)",
                "  삭제 동기화: 0개 삭제",
            ],
        )

        self.assertEqual(
            build_summary_lines(
                {"written": 0, "skipped": 0, "errors": 0},
                {"written": 2, "skipped": 0, "errors": 0},
                1,
                ["tasks/task-a.md"],
                True,
            ),
            [
                "",
                "완료",
                "  일기: 0개 처리, 0개 스킵, 0개 오류",
                "  참조 DB: 2개 처리, 0개 스킵, 0개 오류",
                "  삭제 감지: 1개",
                "  삭제 동기화: 1개 삭제",
                "    tasks/task-a.md",
            ],
        )


if __name__ == "__main__":
    unittest.main()
