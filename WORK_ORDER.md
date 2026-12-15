# 작업지시서 — 제안요청서 초안 마법사·양식·Word 출력·동향 리포트 (후속 작업)

작성일: 2026-12-09 · 정리: 2026-12-15 (끝난 작업은 뺌)

이 문서는 조달청 'AI RFP 자동생성'과 비슷한 흐름(빈 양식 → 최소 정보 입력 → 초안 → 쓰던 제안요청서 위에 초안)과
월간 동향 리포트를 이 저장소에 만든 작업을 넘겨받아 이어 갈 사람(개발자·AI)을 위한 것이다. 1장은 지금 상태, 2장은 남은 할 일이다.

**끝난 작업의 자세한 기록**(측정값·고친 까닭·해 보고 뺀 방법)은 2026-12-15 정리 전 판에 있다:
`git show d8c04f1:WORK_ORDER.md` (C-1~C-5, P1~P3).

---

## 0. 작업 규칙

- 브랜치를 만들지 않고 **main 에 바로 커밋**한다.
- 커밋 메시지 끝에 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` (AI 가 커밋할 때).
- 사용자 개인정보(이메일 등)는 외부 서비스 요청에 넣지 않는다.
- `.gitignore` 는 **허용 목록 방식**이다(`*` 로 다 막고 `!` 로 연다). 새 종류의 파일(예: `.json`, `.md`)을 추가하면
  허용 목록에 넣었는지 `git status` 로 꼭 확인한다. (`pipeline/rfp_template/standard.json` 이 이 때문에 빠질 뻔했다.)
- DB 구조를 바꾸기 전에는 `db.sqlite3` 를 `db.sqlite3.bak-YYYYMMDD-<이름>` 으로 복사해 둔다.
- 테스트
  - 전체: `PYTHONIOENCODING=utf-8 .venv/Scripts/python manage.py test pipeline` (약 2분, 539개. 테스트 중에는 빠른 비밀번호 해시를 씀)
  - Word 출력·테스트 전에 `.venv/Scripts/python restore_docx.py` (보안 프로그램이 빈 서식 파일을 지움, CLAUDE.md)
  - 마법사·양식·표만: `... manage.py test pipeline.tests_wizard` (약 40초, 72개)
  - 셸에서 한글 코드를 돌릴 때는 stdin 대신 `manage.py shell -c "exec(open(r'경로', encoding='utf-8').read())"`.

---

## 1. 지금 상태

### 1.1 기능 흐름

| 단계 | 화면 / 주소 | 내용 |
|---|---|---|
| 1 사업 유형 | `drafts/wizard/` | 사업 유형 고르기 (`wizard.BIZ_TYPES`) |
| 2 양식 | 〃 | **표준 양식** / **쓰던 제안요청서 올리기**(HWP·HWPX·PDF) / **DB 에서 고르기** |
| 3 기본 정보 | 〃 | 발주기관·기간·예산·배경·목표·범위·일정·효과 등 (`forms.META_FIELDS`). 적은 글은 바꾸지 않고 그대로 문서에 들어감 |
| 4 기준 설정 | 〃 | 요구사항 후보를 고를 기준 (비슷한 사업 수가 적으면 범위를 넓힘) |
| 만들기 | 〃 → `drafts/<pk>/` | 이 단계에서만 초안 저장. 중간에 그만두면 아무것도 안 남음(양식으로 올린 파일은 등록됨) |
| 옛 이름 바꾸기 | `drafts/<pk>/names/` | 원문 유지 장에 남은 옛 사업명·기관명을 한 곳씩 보며 바꾸기/건너뛰기/모두 바꾸기 |
| 내려받기 | `rfp.docx`, `rfp.pdf`, `export.docx`, `export.pdf`, `export.xlsx` | 제안요청서 전체 / 요구사항 정의서 |

쓰던 제안요청서를 양식으로 쓰면 **개요·요구사항 장만 새로 쓰고**, 나머지 장(보안·입찰 안내·평가 등)은 원문을 유지한다.

### 1.2 주요 파일

| 파일 | 역할 |
|---|---|
| `pipeline/wizard.py` | 마법사 상수·요구사항 후보·`create_draft` |
| `pipeline/rfpdoc.py` | 양식 문서의 장 나누기(`outline`, `_heads`), 장 종류 판단(`kind_of`), 표준 양식(`standard`), 자리표시 채우기(`fill`), 옛 이름 찾기·바꾸기(`name_spots`, `replace_spot`, `after_replace`) |
| `pipeline/docs/layout.py` | **표 모양을 살린 글** 형식 (아래 1.3) |
| `pipeline/docs/extract.py` | HWP/HWPX → 일반 글 + 표 모양 글(`layout_file`, `hwp_layout`, `hwpx_layout`), 칸 서식(`_hwp_styles`, `_hwpx_styles`) |
| `pipeline/store.py` | 문서 등록 시 `Document.layout` 저장, `layout_text(d)` (없고 원본이 있으면 그때 만듦) |
| `pipeline/docx_export.py` | Word 만들기: `rfp_docx`(전체), `requirements_docx`, 표 그리기 `_table`·`_cell_look` |
| `pipeline/pdf_export.py` | Word → PDF (LibreOffice 또는 MS Word COM, 없으면 안내) |
| `pipeline/rfp_template/main.json` | 기본(표준) 양식(2026-12-10 부터). 정보화 컨설팅 RFP 1건에서 기관·사업 고유 내용을 지움. 10장, 표 53개. `manage.py build_main_template` 로 만듦 |
| `pipeline/rfp_template/standard.json` | 옛 표준 양식(2022 기반). 지금은 쓰지 않고 `build_standard_template` 재현 확인용으로만 둠. 표 40개 |
| `pipeline/tests_wizard.py` | 마법사·양식·표·서식 테스트 |
| 마이그레이션 0015~0018 | `Draft.biz_type/meta/template/sections/old_names/name_skips`, `Document.layout` |
| `pipeline/rfp_template/construct.json` | 구축 양식(철도공사 업무지원시스템 통합 구축 용역). 신규 구축·고도화·유지보수는 이것, ISP·컨설팅은 `main.json` (`rfpdoc.template_kind`) |
| `pipeline/docs/pdf_layout.py` | PDF → 표 모양 글(선으로 칸 찾기, 서식·선·정렬·부분 모양·자간). 무거운 쪽은 글 줄만, 화면 등록은 백그라운드(`store.layout_later`) |
| `pipeline/stdreq.py` | 표준 요구사항 사전(여러 기관 공통 항목, 기관 수 근거), 동향 요구사항, 검토 화면 `/manage/std-reqs/` |
| `pipeline/skeleton.py` | 사업유형별 필수 골격 주제와 기본 문구(철도공사 문체). 문구를 고치면 예전 문구를 `LEGACY_LINES` 에 더할 것 |
| `pipeline/reqparams.py` | 마법사 4단계 고르기 칸 7개 분류(성능·보안·연계·데이터 이관·테스트·프로젝트 지원·품질), 값은 `Draft.meta["params"]` |
| `pipeline/infopick.py` | 마법사 3단계 짧은 칸 후보(사업기간·사업예산·계약방식) |
| `pipeline/drafting.py`, `pipeline/coverage.py` | 초안 점검(자리표시·중복·다른 값 등), 사업 범위·목표 대조 |
| `pipeline/report.py`, `pipeline/newstrend.py` | 월간 동향 리포트 (아래 1.4) |
| `pipeline/articles.py`, `pipeline/sources/news.py`, `pipeline/hotterms.py`, `pipeline/termdefs.py` | IT 뉴스 기사 저장, 업계 동향 용어 뽑기, 기본 설명 |
| `manage.py eval_wizard` | 마법사 요구사항 고르기·초안을 실제 제안요청서와 맞춰 보는 검증 (결과 `05_산출물/검증/`) |

장 종류(`kind`): `overview`(사업 개요, 새로 씀) · `requirements`(요구사항, 새로 씀) · `keep`(원문 유지) · `common`(표준 양식 공통 장) · `guide`(작성 안내만).
자리표시: `{발주기관} {사업명} {사업기간} {담당부서} {담당자} {연락처}`. `[작성 필요…]`·`[확인 필요]` 로 시작하는 줄은 Word 에서 색·기울임으로 표시.

### 1.3 표 모양 글 형식 (`Document.layout`, 양식 장 본문)

보통 줄은 그대로, 표 하나는 한 줄: `[[표]]` + JSON

```json
{"nr": 2, "nc": 2, "w": [100.0, 300.0],
 "cells": [{"r":0,"c":0,"rs":2,"cs":1,"t":"구분",
            "bg":"000080","fg":"FFFFFF","b":1,
            "bd":[null,["dotted",0.5,"999999"],["single",0.5,"000000"],["double",1.5,"000000"]]}]}
```

- `w`: 열 너비(pt). 원본 칸 너비로 계산(`layout.col_widths`). 쪽보다 넓으면 Word 에서 같은 비율로 줄임
- `bg` 배경, `fg` 글자 색, `b` 굵게, `bd` 선 [왼, 위, 오른, 아래] (`null` = 선 없음). 원본에 있을 때만 들어감
- 표 안의 표는 바깥 칸의 글로도 풀어 넣음 (`layout.inner_text`: 행마다 한 줄 'a │ b', 칸 하나뿐인 행은 그 글 그대로).
  그 표 모양은 칸 키 `tb` = `[{"at": 줄 번호, "tbl": 표}]`. 글과 맞을 때만 Word 칸 안에 표로 그림(`layout.inner_tables`)
- 검색·요구사항 분석용 `Document.text` 와 따로 저장(그쪽 표는 '│' 한 줄 형식 그대로)

서식 출처: HWP 는 DocInfo 의 BorderFill(칸 LIST_HEADER 32번째 바이트의 번호, 1부터)·CharShape(PARA_CHAR_SHAPE),
HWPX 는 `Contents/header.xml` 의 `borderFill`·`charPr`, 표준 양식은 뷰어 XHTML 의 td/span 스타일.

### 1.4 월간 동향 리포트 (`/report/`)

- **1부 IT 산업 동향 키워드**: 그 달 IT 뉴스 기사(`NewsArticle`)에 나온 업계 동향 용어 워드클라우드(40개). 용어에 마우스·Tab →
  설명·기사 수·대표 기사, 누르면 용어 화면 `/trends/term/<pk>/`(설명·월별 기사 수·기사·제안요청서·사업명 공고).
  증가·감소는 두 달 모두 같은 방식으로 모은 기사(Google 뉴스, 검색어 `articles.SEEDS`) 안의 비중으로 봄.
- **2부 타 기관 제안요청서 요구사항 동향**: 기능 요구사항 명칭 키워드 변화(최근 N개월 vs 그 앞), 주요 요구사항 키워드, 분야별 사업 수.
- 기사 모으기: `fetch_news` (RSS 22곳 + 과기정통부 보도자료 + Google 뉴스). 작업 스케줄러 `RFP-Trend-News` 가 08:45 부터 3시간마다 피드,
  매일 자동 수집(`collect_daily` → `hot_terms`)이 Google 뉴스 최근 2일과 용어 뽑기. 지난 기사 채우기 `fetch_news --since YYYY-MM-DD`(이어받기).
- 용어 관리: 관리 화면 '업계 동향 용어'(직접 더하기·별칭·뉴스 검색어·설명·제외). `<피클>` 꺾쇠 별칭은 낱말로만 찾음.
  '승인' 용어만 Google 뉴스에서 따로 검색. 설명이 비면 `termdefs.py` 기본 설명, `hot_terms --define` 은 로컬 AI 초안.
- 리포트는 만든 때 모습 그대로 JSON 저장. 월중에 만든 리포트(`data["as_of"]`)는 다음 달 첫 자동 수집이 다시 만듦.

---

## 2. 할 일

**방향 (사용자 결정 2026-12-15)**: 당분간 **업계 동향 살피기에 집중**하고 제안요청서 초안 작성은 신경 쓰지 않는다.
동향 일은 T, 초안 작성 일은 맨 아래 '보류'에 둔다. 순서는 T 번호 순.

### T-1. 지난 기사 채우기 마치고 리포트 다시 만들기 — 🟡 진행 중
- `fetch_news --since 2025-01-01` 이 최근 주부터 거꾸로 채우는 중(2026-12-15 에 11월 중순까지). Google 이 30~100번 요청마다 429 로 막아
  하루 넘게 걸림. 멈추면 같은 명령을 다시 실행(받은 (검색어, 기간)은 `05_산출물/logs/news_backfill_done.json` 에 남아 건너뜀).
- 처음 실행은 승인 용어(MCP·AX·PQC·RAG·LLM·온디바이스 AI 등)를 넣기 전에 시작해 그 검색어는 소급 안 됨 → 끝난 뒤 한 번 더 실행.
- 끝나면: 2026-11 이전 리포트, 그리고 비교 기준(지난달)이 바뀌는 2026-12 리포트를 다시 만들기(`make_report --month YYYY-MM`, 11월은 `--ai` 도).

### T-2. 업계 동향 용어 정리 (사용자) — ⬜
- 워드클라우드에 남은 애매한 자동 용어: RAN·버드·톡톡박사·모두아이·메가존클라우드·네이버클라우드·M.AX 얼라이언스·에이닷올·CES 2027
  → 관리 화면 '업계 동향 용어'에서 용어가 아니면 '제외', 같은 말이면 한쪽 별칭으로 합치고 제외.
- 리포트 주시 용어는 지금 '제외' 안 한 용어 전부(잡음 꼴만 거름). 승인 용어만 올릴지 정할 것.

### T-3. 2부 정확도 · 요구사항 읽은 사업 늘리기 — ⬜
- 표본: 3개월 구간이면 사업 70~90개라 작음 → 비교 구간 최소 6개월 고정, 또는 사업 수 대신 '몇 개 기관'으로 셈.
- 분야 편중: 교육 분야 사업 몇 건이 '성적·수업'을 새 키워드로 만듦 → 분야별로 보거나 한 분야에서만 나온 말 표시.
- **먼저**: 요구사항을 읽은 사업이 전체의 약 2.5%(938/37,468) → 매일 제안요청서 받는 수(`collect_daily --docs-limit`, 기본 20)를 늘리기
  (나라장터 호출 한도 확인). 쌓이는 데 시간이 걸리므로 일찍 시작할수록 좋음. 2부 '타 기관' 분석의 가장 큰 병목.

### T-4. 리포트 1부에 '이달의 업계·정책 이슈' — ⬜
- 이슈(용어 묶음, 예: 모두의 AI·AI 에이전트 접근 차단) 마다 ① 기사 수 추이·대표 기사(지금 워드클라우드 풍선에 있음)
  ② **관련 공고**: 사업명 기준(사업 37,000여 건 전체)으로 그 달 공고를 금액·기관과 함께 (지금은 용어 화면에만 사업명 목록, 금액 없음)
  ③ **RFP 시사점** 문장(예: 기관 서비스 API 개방·외부 AI 에이전트 접근 정책): 로컬 AI 가 기사만 근거로 초안, 관리자가 고치는 칸을 Report 에 둠.
- 용어 **분류**(정책·서비스·기술)를 HotTerm 에 두고 관리 화면에서 정하게 → 이슈 묶기·워드클라우드 색에 씀.

### T-5. 사전규격 공고를 선행 지표로 — ⬜
- 사전규격 공고(약 29,700건)는 본공고보다 먼저 나옴 → 사전규격 문서의 요구사항·사업명에서 '곧 RFP 에 나올 말'을 따로 보여 주기.

### T-6. 이번 달 '진행 중' 리포트 표시 — ⬜
- 지금은 이번 달도 '리포트 생성'으로 만들 수 있고 다음 달에 다시 만들어짐(`as_of`). 남은 것: 화면에 '진행 중(○일 기준)' 표시,
  매일 자동 수집 때 이번 달 리포트를 새로 계산할지.

### T-7. 뉴스 출처 늘리기 — ⬜
- 정책브리핑(korea.kr) RSS 주소가 2026-12-15 에 404. 행정안전부·조달청 보도자료 RSS 를 찾아 `news.FEEDS` 에 더하기.
  디지털데일리·보안뉴스(HTML 을 돌려줌)·매일경제·바이라인·플래텀(403)은 뺀 상태.

### 보류 — 초안 작성 (사용자 결정 2026-12-15, 동향 일을 먼저)

### D-1. 기관 담당자 확인 (사용자) — ⬜
- 필수 골격 기본 문구(`skeleton.py`, Claude 가 씀)의 기본값: 하자보수 12개월·모의 이관 3회 등, '일정 시간 미사용 시 자동 로그아웃'의 시간.
- 표준 요구사항 사전 검토 대상 68개(상태 'Claude 정리(확인 전)')를 사람이 보고 '검토 완료'로 (`/manage/std-reqs/`, 로컬 `검토_체크리스트.md`).
  같이 볼 것: 동향 요구사항에 남은 특정 사업 말('OO 시스템 챗봇에 적합한…'), 표에서 온 짧은 조각('ID : 개인정보취급자 식별정보 /'),
  정의가 이름 되풀이인 항목, 'Claude 정리' 글의 군더더기 줄(재현율은 높고 정밀도는 낮음).
- 판단: 'Claude 정리' 항목(철도공사 아닌 사업)을 사전 대신 '한 건에서 고른 원본'으로 바꿀지 (지금은 사전 그대로).

### D-2. Word·한글이 있는 PC 에서 눈으로 확인 — ⬜ (이 노트북은 Word 2013 이 COM 으로 안 열리고 한글이 없음)
- 표준 양식·HWP 양식·HWPX 양식 초안 Word 3개를 Word 로 열어 경고 없이 열리는지 (로컬 `05_산출물/P1-2_Word확인/`). LibreOffice 로는 확인함.
- 한글에서 원본과 나란히: 칸 정렬·행 높이, 일정표 '착수보고' 행의 `cellzoneList`(칸 모양과 영역 모양 중 무엇이 위인지 → 반영 여부 결정).
- 기본 양식 원본 서식(별지)의 법령 개정 여부.

### D-3. 마법사 요구사항 고르기 더 나아지게 — ⬜
- 정답에 드문 체크로 남은 인수인계·인수테스트·교육지원 같은 비기능 요구사항: 이름이 사업마다 달라(인계인수/인수인계 방안) 맞춰 보기에서
  빠지는 것인지 먼저 확인.
- 추진 배경·사업 목표를 후보 고르기에 쓰지 않음, 세부내용 글의 질은 재지 않음.
- '꼭 넣을 기능' 5개 상한을 범위 조각만큼 늘릴지(만들기 시간 확인 필요).

---

## 3. 알려진 주의점

- HWP 표 캡션이 칸처럼 읽혀 위치 값이 엉뚱하게 큰 경우가 있다 → `layout.grid` 가 문서가 밝힌 표 크기 밖의 칸을 버린다. 이 처리를 빼면 Word 만들기가 멈출 수 있다(`MAX_TABLE_CELLS = 20000` 안전장치도 있음).
- python-docx 의 `table.cell()` 은 부를 때마다 표 전체를 다시 계산한다 → `_table` 은 칸을 한 번에 받아 둔다. 큰 양식에서 43초 → 2초.
- Word 는 `w:tcPr` 안 요소 순서(tcW, gridSpan, vMerge, tcBorders, shd…)와 `w:tcBorders` 안 순서(top, left, bottom, right)가 틀리면 파일을 못 연다 → `_tcpr_put` 과 테스트 `test_docx_cell_look` 이 지킨다.
- HWP 색(COLORREF)은 BGR 순서다(`_bgr`). 선 종류 0 = 선 없음, 1 = 실선, 8 = 이중선.
- 옛 표준 양식(standard.json)의 법령 개정일 같은 날짜는 그대로 두고, '작성일' 줄의 날짜만 `[작성 필요: 날짜]` 로 바꿨다.
- 보안 프로그램이 `.hwpx` 도 지우므로 표준 양식 원본은 `.hwpx.src` 로 둔다(`build_main_template` 기본 경로).
- 보안 프로그램이 python-docx 의 `site-packages/docx/templates/default.docx` 를 지운 적이 있다(2026-12-10, `.venv`·시스템 Python 둘 다).
  `docx_export._blank_template` 이 저장소의 백업 `pipeline/rfp_template/default_docx.bak`(python-docx 1.2.0 사본, 확장자만 바꿈)으로
  되살리고, 쓸 수 없으면 백업을 바로 연다. python-docx 버전을 올리면 백업도 새 `default.docx` 로 바꿀 것.
- 같은 때 보안 프로그램이 프로젝트 안의 `.csv`·`.docx` 도 지웠다. 사람이 관리하는 입력 CSV(`03_RFP수집/RFP_수집목록.csv`,
  `99_참고자료/IT용어사전.csv`)는 `keepcopy.guard` 가 읽을 때마다 같은 폴더에 `<이름>.bak` 사본을 맞추고, 지워졌으면 되살린다.
  `RFP_수집목록.csv` 는 2026-12-10 DB 에서 다시 만듦(`타기관/` 12건, 열은 `import_rfps` 설명대로). 결과 CSV(동향 키워드 등)는 명령으로 다시 만든다.
  새로 사람이 관리하는 파일을 추가하면 읽는 곳에서 `keepcopy.guard(path)` 를 부를 것.
- Google 뉴스 검색 RSS 는 빠르게 물으면 30~100번 만에 429 로 막는다. `articles.backfill` 은 검색 사이 4초, 막히면 5분씩 기다렸다 다시.
  워드클라우드는 그 용어를 검색어로 모은 기사를 세지 않는다(승인한 용어만 따로 검색하므로).
- 표준 양식 원본(`99_참고자료/표준양식_원본/`, `기본양식_원본/`)은 담당자 실명이 있어 저장소에 없다. 원본 사이트에서 내려가면 다시 만들 수 없으니 로컬 사본을 지우지 말 것.
- 이미 등록된 PDF 87건·HWP 대부분은 원본이 지워져 표 모양 글을 다시 만들 수 없다('칸 | 칸'). 원본을 다시 받아 넣으려면 DB 를 많이 바꾸므로 먼저 물어볼 것.
- 속도 잴 때: 이 PC 는 몇 초 계속 돌면 CPU 가 약 3배 느려진다 → 새 프로세스에서 번갈아 잴 것.
