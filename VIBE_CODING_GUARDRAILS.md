# Vibe Coding Guardrails

## 목적

이 문서는 실제 프로젝트 운영 규칙이 아니라, 빠르게 코딩하는 과정에서 민감 정보와 개인 식별 정보가 Git에 섞이지 않도록 막는 작업용 가드레일이다.

## 절대 넣지 않는 것

- 실제 API 키, access token, refresh token, client secret
- 실제 Notion DB ID, page ID, collection URL, 사용자 고유 ID
- 실제 개인 이메일, 개인 로컬 절대 경로
- 실제 개인 노트 제목, 내부 문서 링크, 비공개 운영 정보

실제 값이 필요하면 비추적 로컬 파일이나 배포 환경 변수에만 둔다.

## 코딩 중 기본 원칙

1. 예제 파일에는 항상 placeholder만 넣는다.
2. 새 설정 파일을 만들면 먼저 추적 대상인지 비추적 대상인지 결정한다.
3. 로컬 산출물, OAuth 파일, mirror 데이터, 개인 메모는 기본적으로 추적하지 않는다.
4. 커밋 메시지와 본문에도 개인 노트 제목, 이메일, 내부 식별자를 적지 않는다.
5. 에러 로그나 디버그 출력이 페이지 제목, 페이지 ID, 절대 경로를 과도하게 노출하지 않게 한다.

## 커밋 전 빠른 체크

1. `git status --short`
2. `git diff --cached`
3. `git diff HEAD~N..HEAD`
4. `git log --format="%H%x09%an%x09%ae%x09%s" --all`
5. 필요하면 `git grep` 으로 reachable history 전체 검색

## 민감 정보가 섞였을 때

1. 아직 커밋 전이면 파일 수정 후 `.gitignore` 를 먼저 고친다.
2. 이미 커밋했으면 히스토리 재작성 여부까지 바로 판단한다.
3. 이미 원격에 올라갔으면 force-push 외에 fork, PR, release cache 노출까지 따로 본다.

## 파일 추적 기준

- Git에 포함: 규칙, 체크리스트, 템플릿, placeholder 예시
- Git 제외: 개인 메모, 실제 식별자, 실제 배포값, 로컬 점검 결과

개인용 세부 메모가 필요하면 `VIBE_CODING_GUARDRAILS.local.md` 같은 비추적 파일로 분리한다.
