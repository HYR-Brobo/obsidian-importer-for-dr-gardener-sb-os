# LLM Wiki — 운영 스키마

## 환경

- venv: `$VENV/bin/python` (예: `~/.venv` 또는 `~/py_venv/.venv`)
- 스크립트: `$PROJECT_ROOT/scripts/fetch.py`
- 설정: 비추적 `$PROJECT_ROOT/.env.local` 또는 프로세스 환경 변수 (`.env.example` 참고)
- Obsidian vault: `$OBSIDIAN_VAULT` (`.env.local` 또는 환경 변수에 설정)
- mirror 디렉토리: `$OBSIDIAN_VAULT/mirror/`

## 스크립트 실행

```bash
# 없는 것만 추가 (diary + diarybooks + PARA, 삭제도 자동 반영)
python scripts/fetch.py

# 전체 덮어쓰기 (diary + diarybooks + PARA, 삭제도 자동 반영)
python scripts/fetch.py --all
```

## mirror 디렉토리 구조

```
second-os/mirror/
├── log.md            # 활동 로그 (append-only)
├── .state.json       # 마지막 실행 시각 + 미러 관리 파일 추적
├── diary/            # 일기 mirror 페이지
│   └── YYYY-MM-DD_제목.md
├── diarybooks/       # 일기장 mirror 페이지
├── areas/            # PARA — 영역·자원
├── goals/            # PARA — 목표
├── projects/         # PARA — 프로젝트
├── tasks/            # PARA — 할일
└── notes/            # PARA — 노트
```

## 파일명 규칙

- 형식: `YYYY-MM-DD_제목슬러그.md`
- 제목에서 공백·쉼표·마침표·특수문자 → `-` 치환, 연속 `-` 압축
- 예: `2026-04-23_도커-찍먹-제미나이-cli설치해봄.md`
- 이유: Obsidian 마크다운 링크에서 공백·쉼표가 파싱 오류 유발

## 일기 mirror 페이지 형식

```markdown
---
title: "제목"
date: YYYY-MM-DD
source: https://notion.so/...
highlight: "오늘의 하이라이트"
favorite: false
tags: [일기]
---

# 제목

**날짜:** YYYY-MM-DD
**하이라이트:** ...

(본문)
```

## Notion DB

실제 Notion DB ID, 토큰, 개인 식별자는 추적 파일에 적지 않는다. 로컬 비추적 설정 파일(`.env.local`/`.env`) 또는 배포 환경 변수에만 둔다.

- DB: 일기
- ENV: `NOTION_DIARY_DB_ID`
- 주요 프로퍼티: 날짜, 제목, 오늘의 하이라이트, 기분, 즐겨찾기, 일기장
- 본문 섹션: Story / Feelings / Decisions / Insights / Actions
- DB: 일기장
- ENV: `NOTION_DIARYBOOKS_DB_ID`
- 주요 프로퍼티: 이름, 일기
- PARA DB ENV: `NOTION_AREAS_DB_ID`, `NOTION_GOALS_DB_ID`, `NOTION_PROJECTS_DB_ID`, `NOTION_TASKS_DB_ID`, `NOTION_NOTES_DB_ID`

## 운영 규칙

1. **raw 소스는 건드리지 않는다** — Notion은 원본, mirror는 읽기 전용 복사본
2. **중복 처리 안전** — 같은 날짜 항목을 다시 실행하면 파일이 덮어쓰여진다 (최신 내용 반영)
3. **삭제 동기화는 기본 동작** — 테스트 모드를 제외하고 `.state.json`에 기록된 미러 파일 중 현재 노션 결과에 없는 파일은 자동 삭제
4. **log.md는 append-only** — 절대 수정하지 않음
5. **실제 비밀값·개인 식별자 비커밋** — 토큰, DB ID, 사용자 고유 ID는 추적 파일 금지. `.env.local` 또는 배포 환경 변수만 사용
6. **피드백 → CLAUDE.md 업데이트** — 형식, 규칙 변경사항은 여기에 기록


## 향후 확장 예정

- [ ] 기분 DB 연결 (relation)
- [ ] 주간/월간 요약 페이지 자동 생성
- [ ] 키워드 태그 자동 추출
