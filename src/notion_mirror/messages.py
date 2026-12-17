"""Korean CLI and terminal surface messages."""

APP_DESCRIPTION = "Notion → Obsidian mirror 복사"

OPTION_HELP_ALL = "전체 덮어쓰기"
OPTION_HELP_TEST = "DB별 10개만 처리"
OPTION_HELP_DAY = "최근 1일 변경 범위를 재검사"
OPTION_HELP_WEEK = "최근 7일 변경 범위를 재검사"
OPTION_HELP_DELETE = "휴지통 조회 기반 삭제 동기화"

ERROR_UNKNOWN_OPTION = "알 수 없는 옵션: {option}"
ERROR_SINGLE_WINDOW_OPTION = "기간 옵션은 하나만 사용할 수 있습니다."
ERROR_DYNAMIC_WINDOW_MINIMUM = "day 옵션의 숫자는 1 이상이어야 합니다."
ERROR_WINDOW_OPTION_CONFLICT = "기간 옵션은 --day, --week, --Nday 중 하나만 사용할 수 있습니다."

MODE_INCREMENTAL = "증분 갱신"
MODE_FULL = "전체 덮어쓰기"
MODE_TEST_SUFFIX = " [DB별 {limit}개]"
MODE_INCREMENTAL_SUFFIX = " [최근 {window_days}일]"
MODE_INCREMENTAL_AUTO_SUFFIX = " [로컬 mirror 최신 수정 기준 자동]"

RUN_HEADER_SETTINGS_FILE = "설정 파일: {path}"
RUN_HEADER_VAULT_RAW = "Vault 설정값: {value}"
RUN_HEADER_VAULT_REWRITTEN = "Vault 경로 보정: {raw} -> {resolved}"
RUN_HEADER_VAULT_RESOLVED = "Vault 적용 경로: {value}"
RUN_HEADER_PRUNE_NOTICE = "--delete 옵션으로 삭제 동기화가 활성화됩니다."

FETCH_LOG_TITLE = "fetch"

SUMMARY_TITLE = "완료"
SUMMARY_DIARY = "  일기: {written}개 처리, {skipped}개 스킵, {errors}개 오류"
SUMMARY_PARA = "  참조 DB: {written}개 처리, {skipped}개 스킵, {errors}개 오류"
SUMMARY_PRUNE_DETECTED = "  삭제 감지: {count}개"
SUMMARY_PRUNE_NONE = "  삭제 감지: 0개 (휴지통 query 결과 없음)"
SUMMARY_PRUNE = "  삭제 동기화: {count}개 삭제"
SUMMARY_PRUNE_NO_MATCH = "  참고: 삭제 후보는 있었지만 삭제된 로컬 파일은 없습니다."
SUMMARY_PRUNE_PATH = "    {path}"

QUERY_DIARY = "일기 조회 중.."
QUERY_PARA = "참조 DB 조회 중.."
QUERY_LIMIT_SUFFIX = " [최대 {limit}개]"
QUERY_DB_LIMIT_SUFFIX = " [DB별 최대 {limit}개]"
QUERY_FOUND = "  {count}개 항목 발견"
QUERY_FOUND_WITH_DELETE = "  {count}개 항목 발견, 삭제 감지 {retired_count}개"
QUERY_SECTION_TOTAL = "총 {count}개"
QUERY_SECTION_TOTAL_WITH_DELETE = "총 {count}개, 삭제 감지 {retired_count}개"
QUERY_REFERRERS = "영향받은 referrer 재조회: {count}개"

SAVE_SECTION = "{label} 저장 중... ({total}개)"
SAVE_PROGRESS = "  {current}/{total}"
SAVE_SKIPPED = "  {count}개 스킵 (이미 존재)"
SAVE_FILENAME = "  → {filename}"
SAVE_ERROR = "    오류: {error}"
SAVE_SECTION_ERROR = "    오류 ({section}/{title}): {error}"

STATE_SKIP_ON_ERROR = "오류가 있어 .state.json 갱신과 삭제 동기화를 건너뜁니다."

BLOCK_RENDER_ERROR = "  block render error ({block_type}:{block_id}): {error}"
PAGE_RENDER_ERROR = "  page body render error ({page_id}): {error}"
CHILD_BLOCK_ERROR = "> ⚠️ 하위 블록 로드 실패: {error}\n"

RETRY_TRANSPORT = (
    "  {request_name} retry {attempt}/{max_attempts} after {exc_type}: {error}"
)
RETRY_HTTP = "  {request_name} retry {attempt}/{max_attempts} after HTTP {status_code}"
REQUEST_ERROR = "  {request_name} error {status_code}: {body}"

OPTION_HELP_PAGE = "Sync one page (repeatable)"
