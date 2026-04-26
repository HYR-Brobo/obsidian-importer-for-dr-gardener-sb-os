# Notion Mirror

Notion의 일기/PARA 데이터소스를 읽어서 Obsidian vault의 `mirror/` 아래에 Markdown 파일로 복사하는 스크립트입니다.

처음 쓰는 사람은 아래 순서대로 진행하면 됩니다.

## 처음 쓰는 순서

1. Python과 Obsidian vault 경로를 준비합니다.
2. Notion integration을 만들고, 대상 데이터소스에 공유합니다.
3. 이 저장소에 의존성을 설치합니다.
4. `.env.local`을 만들고 Notion token, 데이터소스 ID, vault 경로를 넣습니다.
5. `--test`로 연결이 되는지 확인합니다.
6. `--all`로 첫 전체 동기화를 실행합니다.
7. 이후에는 기본 실행으로 최근 변경분만 동기화합니다.

## 1. 준비물

- Python 3.10 이상 권장
- Notion integration token
- 각 Notion 데이터소스에 대한 접근 권한
- Obsidian vault 경로

설치 의존성은 아래 2개입니다.

- `requests`
- `python-dotenv`

## 2. Notion에서 먼저 할 일

이 프로젝트는 아래 8개 데이터소스를 관리합니다.

- `diary`
- `diarybooks`
- `areas`
- `goals`
- `projects`
- `tasks`
- `notes`
- `books`

처음 설정할 때는 아래 3가지를 먼저 끝내면 됩니다.

1. Notion integration을 만듭니다.
2. 위 8개 데이터소스를 그 integration에 공유합니다.
3. 각 데이터소스의 ID를 복사해 둡니다.

### 필요한 값

- `NOTION_API_KEY`
  - Notion integration secret입니다.
- `NOTION_*_DATA_SOURCE_ID`
  - 코드가 직접 조회할 Notion 데이터소스 ID입니다.
  - 보통 대상 데이터소스 URL에 있는 32자리 ID를 사용하면 됩니다.
- `OBSIDIAN_VAULT`
  - Markdown 파일을 쓸 Obsidian vault의 루트 경로입니다.

중요한 점은 아래 둘이 동시에 맞아야 한다는 것입니다.

- `.env.local`에 넣은 데이터소스 ID가 실제 대상 데이터소스여야 합니다.
- 그 데이터소스가 Notion integration에 공유되어 있어야 합니다.

## 3. 로컬 설치

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

PowerShell이 아니라 다른 셸을 쓰면 가상환경 활성화 명령만 환경에 맞게 바꾸면 됩니다.

## 4. `.env.local` 만들기

처음 설정할 때는 `.env.example`을 복사해서 `.env.local`을 만드는 흐름을 권장합니다.

```powershell
Copy-Item .env.example .env.local
```

이 저장소의 `.gitignore`에는 `.env`, `.env.local`이 들어 있으므로 민감한 값이 커밋되지 않습니다.

### 필수 환경 변수

```env
NOTION_API_KEY=your_notion_integration_token

NOTION_DIARY_DATA_SOURCE_ID=your_diary_data_source_id
NOTION_DIARYBOOKS_DATA_SOURCE_ID=your_diarybooks_data_source_id
NOTION_AREAS_DATA_SOURCE_ID=your_areas_data_source_id
NOTION_GOALS_DATA_SOURCE_ID=your_goals_data_source_id
NOTION_PROJECTS_DATA_SOURCE_ID=your_projects_data_source_id
NOTION_TASKS_DATA_SOURCE_ID=your_tasks_data_source_id
NOTION_NOTES_DATA_SOURCE_ID=your_notes_data_source_id
NOTION_BOOKS_DATA_SOURCE_ID=your_books_data_source_id

OBSIDIAN_VAULT=/path/to/your/obsidian/vault
```

### 값 채우는 기준

- `NOTION_API_KEY`
  - Notion integration secret을 그대로 넣습니다.
- `NOTION_*_DATA_SOURCE_ID`
  - 8개 데이터소스 각각의 ID를 넣습니다.
- `OBSIDIAN_VAULT`
  - vault 루트 경로를 넣습니다.
  - 예: `C:/Users/yourname/Documents/Obsidian/second-os`

### 경로 관련 참고

- Windows에서는 `C:/...` 형식 경로를 쓰는 것이 가장 단순합니다.
- 코드에 Windows 경로 보정이 들어 있어서 `/mnt/d/...` 또는 `/d/...` 같은 형태도 일부 자동 보정됩니다.

### 설정 우선순위

1. 프로세스 환경 변수
2. `.env.local`
3. `.env`

평소에는 `.env.local`만 써 두면 됩니다.

## 5. 첫 실행

처음에는 바로 전체 동기화를 하기보다, 아래 순서를 권장합니다.

### 5-1. 연결 확인

```bash
python scripts/fetch.py --test
```

이 명령은 각 DB에서 최대 10개만 처리합니다.

확인 포인트:

- Notion 인증 오류가 없는지
- 데이터소스 ID가 맞는지
- vault 경로가 원하는 위치로 잡히는지
- `mirror/` 아래에 파일이 생성되는지

### 5-2. 첫 전체 동기화

```bash
python scripts/fetch.py --all
```

기본 실행은 증분 동기화이기 때문에, `mirror/`를 처음 만드는 시점에는 `--all`로 한 번 전체를 받아 두는 편이 안전합니다.

### 5-3. 이후 평소 실행

```bash
python scripts/fetch.py
```

이후에는 기본 실행만으로 최근 변경분을 따라가면 됩니다.

## 6. 자주 쓰는 실행 옵션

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

## 7. 실행하면 무엇이 생기나요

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

- `mirror/.state.json`
  - 다음 실행 때 증분 동기화 기준으로 쓰는 상태 파일입니다.
- `mirror/log.md`
  - 실행 기록이 누적됩니다.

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

## 8. 작동 방식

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

- 우선 로컬 `mirror/`에 이미 있는 관리 파일의 최신 수정 시각을 봅니다.
- 그 값이 없으면 이전 실행에서 저장한 `last_successful_sync_at`을 사용합니다.
- 중복 누락을 줄이기 위해 10분 오버랩을 둔 뒤 `last_edited_time` 기준으로 다시 조회합니다.

즉, 평소에는 기본 실행만으로 최근 변경분을 따라가고, 필요할 때만 `--all`이나 `--Nday`를 쓰는 구조입니다.

### 변경된 페이지 외에도 다시 렌더링하는 경우

증분 동기화에서는 변경된 페이지만 쓰는 것이 아니라, 그 페이지를 참조하던 다른 관리 페이지도 다시 읽어 렌더링할 수 있습니다.

이유는 링크와 관계 표시가 같이 바뀔 수 있기 때문입니다.

### 링크는 어떻게 처리하나요

- Notion page mention이나 relation이 있으면 가능할 때 Obsidian 위키링크로 바꿉니다.
- 현재 실행에서 새로 생성될 파일은 미래 경로 기준으로 링크를 맞춥니다.
- vault 안의 기존 `notes/` 폴더도 스캔해서 같은 slug의 단일 후보가 있으면 링크 대상으로 사용합니다.

## 9. 삭제 동기화 주의점

`--delete`는 편하지만 처음에는 보수적으로 쓰는 편이 좋습니다.

- `--delete`는 성공적으로 동기화가 끝난 뒤에만 동작합니다.
- 실행 중 오류가 있으면 `.state.json` 갱신과 삭제 동기화를 건너뜁니다.
- `--test`와 함께 쓰면 삭제는 비활성화됩니다.
- 삭제 대상은 `mirror/` 아래에서 이 도구가 관리하는 Markdown 파일만입니다.
- 로컬 파일에 `notion_page_id`가 없으면 관리 파일로 보지 않습니다.

권장 순서는 아래와 같습니다.

1. `--test`로 연결 확인
2. `--all`로 첫 전체 동기화
3. 기본 실행으로 며칠 써 보기
4. 그다음 필요할 때 `--delete` 사용

## 10. 문제 해결

### `Missing required env var ...`

필수 환경 변수가 비어 있다는 뜻입니다.

아래부터 확인하면 됩니다.

- `.env.local` 파일이 실제로 있는지
- 변수 이름이 정확한지
- 값이 비어 있지 않은지
- PowerShell 세션 환경 변수로 빈 값이 덮어써지지 않았는지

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

## 11. 테스트

```bash
python -m unittest discover -s tests
```
