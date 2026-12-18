# Notion Mirror
Notion에 있는 세컨드 브레인 OS 데이터소스를 읽어서 Obsidian vault의 `mirror/` 아래에 Markdown 파일로 복사하는 스크립트입니다.

Notion은 LLM이 읽기에 좋은 형식이 아니라는 불편함이 있습니다. MCP로 연결을 해도, 받는 형식에 json구조가 있어서 토큰이 낭비된다는 단점이 있습니다.
LLM wiki에 관심이 있거나 AI한테 나에 대한 자료를 사료로 주는 것에 관심이 있는 사람들은 한번 다운받아서 마크다운 파일 사본을 한번 만들어 보십쇼.


기본 실행은 마지막 실행으로 부터 동기화이며, 필요하면 전체 덮어쓰기, 최근 N일 재다운로드
삭제는 api가 좀 이상해서 삭제는 수동을 권장합니다.

## 무엇을 하나요

- Notion API로 데이터소스를 조회합니다.
- 페이지를 Obsidian용 Markdown으로 렌더링합니다.
- 가능한 경우 Notion 페이지 참조를 Obsidian 위키링크로 바꿉니다.
- 결과 파일을 vault의 `mirror/` 아래에 저장합니다.
- 동기화 상태를 `mirror/.state.json`에 저장해서 다음 실행 때 동기화에 사용합니다.
- `--delete` 옵션을 주면 Notion에서 휴지통으로 간 페이지에 대응하는 로컬 파일도 정리합니다.

## 대상 섹션

이 프로젝트는 아래 8개 데이터소스를 관리합니다. 선택 환경 변수를 넣으면 2개가 더 추가됩니다.

- `diary`
- `diarybooks`
- `areas`
- `goals`
- `projects`
- `tasks`
- `notes`
- `books`
- `routines` (선택, `NOTION_ROUTINES_DATA_SOURCE_ID` — 루틴)
- `daily` (선택, `NOTION_DAILY_DATA_SOURCE_ID` — 더 스택룸 일별 요약)

수식·롤업 값(연속 일수, 완료율 등)은 날짜가 바뀌어도 `last_edited_time`이 바뀌지 않아 사본이 금방 낡으므로 미러에 옮기지 않습니다. 일기의 `기분`(Mood)은 미러 섹션 없이 이름만 frontmatter `mood`에 기록합니다.

## 요구 사항

- Python 3.10 이상 권장
- Notion integration token
- 각 Notion 데이터소스에 대한 접근 권한
- Obsidian vault 경로

설치 의존성은 아래 2개입니다.

- `requests`
- `python-dotenv`

## 설치

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

PowerShell이 아니라 다른 셸을 쓰면 가상환경 활성화 명령만 환경에 맞게 바꾸면 됩니다.

## 처음 사용할 때 `.env` 설정

처음 설정할 때는 `.env.example`을 수정해서 `.env`로 만드는 흐름을 권장합니다.

설정 우선순위는 아래와 같습니다.

1. 프로세스 환경 변수
2. `.env`


### 필수 환경 변수

```env
NOTION_API_KEY=your_notion_integration_token 발급받은 API 키

NOTION_DIARY_DATA_SOURCE_ID=your_diary_data_source_id
NOTION_DIARYBOOKS_DATA_SOURCE_ID=your_diarybooks_data_source_id
NOTION_AREAS_DATA_SOURCE_ID=your_areas_data_source_id
NOTION_GOALS_DATA_SOURCE_ID=your_goals_data_source_id
NOTION_PROJECTS_DATA_SOURCE_ID=your_projects_data_source_id
NOTION_TASKS_DATA_SOURCE_ID=your_tasks_data_source_id
NOTION_NOTES_DATA_SOURCE_ID=your_notes_data_source_id
NOTION_BOOKS_DATA_SOURCE_ID=your_books_data_source_id

OBSIDIAN_VAULT=/path/to/your/obsidian/vault 옵시디언 저장할 경로
```

### 각 값은 무엇인가요

- `NOTION_API_KEY`
  - Notion integration secret입니다.
  - 이 integration을 각 데이터소스에 연결하거나 공유해 두어야 조회가 됩니다.
  발급받는 법:
    노션 사이드 바 선택
    워크스페이스 아이콘 클릭
    설정 클릭
    사이드 바 기능 섹션 연결 클릭
    맨 밑 연결 개발 또는 관리 클릭
    새 통합 API만들기
    생성하기
    API 통합 설정 구성
    구성 아래 엑세스 토큰 복사 = API키 
    콘텐츠 사용권한에서 세컨드 OS 데이터베이스 권한 부여하기 #귀찮으면 상위페이지 권한 부여하면 하위 페이지도 모두 부여됩니다.
- `NOTION_*_DATA_SOURCE_ID`
  - 코드가 직접 조회할 Notion 데이터소스 ID입니다.
  발급받는 법:
    데이터베이스 페이지 파란색 새로생성하기 옆 설정버튼
    데이터 소스 관리
    해당 데이터 소스 이름 옆 ...클릭
    소스 ID 복사
- `OBSIDIAN_VAULT`
  - Markdown 파일을 쓸 Obsidian vault의 루트 경로입니다.
  - 예: `C:/Users/yourname/Documents/Obsidian/second-os`

### 경로 관련 참고

- Windows에서는 `C:/...` 형식 경로를 쓰면 가장 단순합니다.
- 코드에 Windows 경로 보정이 들어 있어서 `/mnt/d/...` 또는 `/d/...` 같은 형태도 Windows 실행 시 일부 자동 보정됩니다.

## 실행 방법

기본 실행:

```bash
python scripts/fetch.py
```

첫 실행 권장:

```bash
python scripts/fetch.py --all
```

기본값은 증분 동기화이기 때문에, 로컬 `mirror/`를 처음 만들 때는 `--all`로 한 번 전체를 받아두는 편이 안전합니다.

## 실행 옵션

| 옵션 | 설명 |
|---|---|
| `--all` | 전체 페이지를 다시 조회하고 로컬 파일을 덮어씁니다. |
| `--test` | 각 DB에서 최대 10개만 처리합니다. 삭제 동기화는 하지 않습니다. |
| `--day` | 최근 1일 변경 범위를 다시 검사합니다. |
| `--week` | 최근 7일 변경 범위를 다시 검사합니다. |
| `--Nday` | 최근 N일 변경 범위를 다시 검사합니다. 예: `--3day`, `--14day` |
| `--delete` | Notion 휴지통 조회를 기준으로 로컬 `mirror/` 파일 삭제까지 동기화합니다. |

기간 옵션은 `--day`, `--week`, `--Nday` 중 하나만 사용할 수 있습니다.

### 자주 쓰는 예시

최근 변경분만 동기화:

```bash
python scripts/fetch.py
```

최근 7일 범위를 다시 검사:

```bash
python scripts/fetch.py --week
```

최근 14일 범위를 다시 검사:

```bash
python scripts/fetch.py --14day
```

전체 다시 받기:

```bash
python scripts/fetch.py --all
```

삭제까지 반영:

```bash
python scripts/fetch.py --delete
```

안전하게 일부만 시험 실행:

```bash
python scripts/fetch.py --test
```

## 작동 방식

실행 흐름은 아래 순서입니다.

1. `.env`/`.env.local`과 프로세스 환경 변수에서 설정을 읽습니다.
2. Notion 데이터소스 8개를 조회합니다.
3. 기본 실행이면 증분 동기화로 동작합니다.
4. 페이지 본문과 relation을 Markdown으로 렌더링합니다.
5. Obsidian vault의 `mirror/` 아래에 파일을 씁니다.
6. 동기화 상태를 `mirror/.state.json`에 저장합니다.
7. `--delete`가 있으면 더 이상 관리 대상이 아닌 로컬 파일을 삭제합니다.

### 기본 증분 동기화는 어떻게 판단하나요

기본 실행인 `python scripts/fetch.py`는 전체를 매번 다시 받지 않습니다.

- 기간 옵션이 있으면 해당 기간을 사용합니다. 기본 실행은 섹션별 마지막 성공 시각(`last_successful_sync_at`)부터 조회합니다.
- 유효한 성공 시각이 없을 때만 로컬 관리 파일의 최신 수정 시각을 사용합니다.
- 중복 누락을 줄이기 위해 10분 오버랩을 둔 뒤 `last_edited_time` 기준으로 다시 조회합니다.

즉, 평소에는 기본 실행만으로 최근 변경분을 따라가고, 필요할 때만 `--all`이나 `--Nday`를 쓰는 구조입니다.

### 병렬 처리와 중단 후 재개

`.env`에서 `NOTION_CONCURRENCY`(기본 4, 1~8), `NOTION_RATE_LIMIT_RPS`(초당 요청 수, 기본 2.8, 0이면 속도 제한 해제), `SYNC_CHECKPOINT_INTERVAL`(배치 크기, 기본 50, 최소 1)을 조정할 수 있습니다.

파일을 쓴 배치마다 `mirror/.state.json`에 진행 상황을 저장합니다. 전체 성공 시에만 동기화 시각을 갱신합니다. 중단 후 같은 증분 명령을 다시 실행하면 수정 시각과 경로가 일치하고 파일이 존재하는 페이지를 건너뜁니다. 참조 갱신 대상과 `--all`, `--test`는 다시 렌더링하며 `--test`는 상태를 저장하지 않습니다.

### 변경된 페이지 외에도 다시 렌더링하는 경우

증분 동기화에서는 변경된 페이지만 쓰는 것이 아니라, 그 페이지를 참조하던 다른 관리 페이지도 다시 읽어 렌더링할 수 있습니다.

이유는 링크/관계 표시가 같이 바뀔 수 있기 때문입니다.

### 링크는 어떻게 처리하나요

- Notion page mention이나 relation이 있으면 가능할 때 Obsidian 위키링크로 바꿉니다.
- 현재 실행에서 새로 생성될 파일은 미래 경로 기준으로 링크를 맞춥니다.
- vault 안의 기존 `notes/` 폴더도 스캔해서 같은 slug의 단일 후보가 있으면 링크 대상으로 사용합니다.

## 출력 구조

산출물은 `OBSIDIAN_VAULT/mirror/` 아래에 생성됩니다.

```text
<OBSIDIAN_VAULT>/
  mirror/
    diary/
    diarybooks/
    areas/
    goals/
    projects/
    tasks/
    notes/
    books/
    .state.json
    log.md
```

파일명 규칙은 대략 아래와 같습니다.

- 날짜가 있는 섹션(`diary`, `tasks`): `YYYY-MM-DD_slug--pageid8.md`
- 그 외 섹션: `slug--pageid8.md`

모든 관리 파일에는 frontmatter에 `notion_page_id`와 `notion_url`이 들어갑니다.

예시:

```yaml
---
title: "샘플 페이지"
type: "project"
notion_url: "https://www.notion.so/..."
notion_page_id: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
---
```

## 삭제 동기화 주의점

`--delete`는 편하지만 처음에는 보수적으로 쓰는 편이 좋습니다.

- `--delete`는 성공적으로 동기화가 끝난 뒤에만 동작합니다.
- 실행 중 오류가 있으면 `.state.json` 갱신과 삭제 동기화를 건너뜁니다.
- `--test`와 함께 쓰면 삭제는 비활성화됩니다.
- 삭제 대상은 `mirror/` 아래에서 이 도구가 관리하는 Markdown 파일만입니다.
- 로컬 파일에 `notion_page_id`가 없으면 관리 파일로 보지 않습니다.

처음에는 `--all` 또는 `--test`로 결과를 확인한 뒤, 그다음부터 `--delete`를 붙이는 흐름을 권장합니다.

## 테스트

```bash
python -m unittest discover -s tests
```

## 문제 해결

### `Missing required env var ...`

필수 환경 변수가 비어 있다는 뜻입니다.

- `.env.local` 파일이 실제로 있는지
- 변수 이름이 정확한지
- PowerShell 세션 환경 변수로 덮어쓴 값이 비어 있지 않은지

부터 확인하면 됩니다.

### Notion에서 아무 것도 안 가져와질 때

아래 둘을 가장 먼저 확인하면 됩니다.

- `NOTION_*_DATA_SOURCE_ID`가 올바른지
- 해당 데이터소스가 Notion integration에 공유되어 있는지

### Vault 경로가 이상하게 잡힐 때

실행 시작 시 콘솔에 아래 정보가 출력됩니다.

- 설정 파일 경로
- 원본 `OBSIDIAN_VAULT` 값
- 실제 적용된 vault 경로

Windows에서 경로 보정이 일어나면 그 내용도 같이 표시됩니다.

## 페이지 단위 동기화와 웹훅

선택 설정인 `POST_SYNC_INDEX_PYTHON`과 `POST_SYNC_INDEX_SCRIPT`를 지정하면 웹훅 페이지 동기화 성공 후 변경·삭제된 Markdown 파일만 외부에서 증분 색인합니다. 제한 시간은 `POST_SYNC_INDEX_TIMEOUT_SECONDS`(기본 120초)로 조절합니다. 색인 실패는 노션 미러링 실패나 재시도를 유발하지 않으며, `webhook.log`에 `index=...`로 결과를 기록합니다.

`python scripts/fetch.py --page-id <PAGE_ID> --page-id <OTHER_PAGE_ID>`로
페이지와 참조 문서를 다시 가져옵니다. 증분 동기화 시각은 유지됩니다.
`--delete`를 추가하면 휴지통, 보관 또는 404인 관리 파일을 제거합니다.
접근 권한이 사라져도 404가 반환될 수 있습니다.

웹훅 라우터에서 `python scripts/webhook_enqueue.py --page-id <PAGE_ID> --event-type page.content_updated`를 호출합니다.
표준 라이브러리만 사용하는 큐가 같은 페이지의 이벤트를 합치고 별도 프로세스
`webhook_runner.py`를 실행합니다. 러너는 30초간 편집이 없거나 최초 이벤트에서
120초가 지나면 삭제 동기화를 포함해 처리하며 실패 시 최대 3회 시도합니다.
빈 큐로 10초가 지나면 종료합니다. 시간 설정은 .env.example, 처리 기록은
.webhook_runtime/webhook.log에서 확인합니다.
