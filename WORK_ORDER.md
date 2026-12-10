# 작업지시서 — 제안요청서 초안 마법사·양식·Word 출력 (후속 작업)

작성일: 2026-12-09 · 기준 커밋: `5f7c2bc` (main)

이 문서는 조달청 'AI RFP 자동생성'과 비슷한 흐름(빈 양식 → 최소 정보 입력 → 초안 → 쓰던 제안요청서 위에 초안)을
이 저장소에 만든 작업을 넘겨받아 이어 갈 사람(개발자·AI)을 위한 것이다. 1장은 지금 상태, 2장은 할 일이다.

---

## 0. 작업 규칙

- 브랜치를 만들지 않고 **main 에 바로 커밋**한다.
- 커밋 메시지 끝에 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` (AI 가 커밋할 때).
- 사용자 개인정보(이메일 등)는 외부 서비스 요청에 넣지 않는다.
- `.gitignore` 는 **허용 목록 방식**이다(`*` 로 다 막고 `!` 로 연다). 새 종류의 파일(예: `.json`, `.md`)을 추가하면
  허용 목록에 넣었는지 `git status` 로 꼭 확인한다. (`pipeline/rfp_template/standard.json` 이 이 때문에 빠질 뻔했다.)
- DB 구조를 바꾸기 전에는 `db.sqlite3` 를 `db.sqlite3.bak-YYYYMMDD-<이름>` 으로 복사해 둔다.
- 테스트
  - 전체: `PYTHONIOENCODING=utf-8 .venv/Scripts/python manage.py test pipeline` (약 50초, 402개. 테스트 중에는 빠른 비밀번호 해시를 씀 → P3-2)
  - 마법사·양식·표만: `... manage.py test pipeline.tests_wizard` (약 40초, 72개)
  - 셸에서 한글 코드를 돌릴 때는 stdin 대신 `manage.py shell -c "exec(open(r'경로', encoding='utf-8').read())"`.

---

## 1. 지금 상태 (완료)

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

---

## 2. 할 일

우선순위: **P1** 먼저, P2 그다음, P3 여유 있을 때.

### P1-1. 표준 양식 만드는 스크립트를 저장소로 옮기기 — ✅ 완료 (2026-12-09)
- 결과: `pipeline/rfp_template/build/`(`source.py` 내려받기·SHA-256 확인, `xhtml_layout.py`, `template.py`),
  명령 `manage.py build_standard_template [--check]`. 원본 77쪽은 담당자 실명·직통 번호가 있어 저장소에 넣지 않고
  로컬 `99_참고자료/표준양식_원본/`에 둔다(없으면 명령이 내려받음). 빈 폴더에서 내려받아 만든 결과가 지금 `standard.json` 과
  같음(표 40개, 흔적 0건)을 확인. 테스트 `test_build_reproduces_standard_json`(원본이 없으면 건너뜀).
- 원본 사이트에서 파일이 내려가면 내려받기가 실패한다 → 로컬 사본을 지우지 말 것.

<details><summary>원래 지시</summary>

- 현재 `standard.json` 을 만든 스크립트(`xhtml2layout.py`, `build_template.py`)와 원본 조각(XHTML 77쪽)이
  **세션 임시 폴더에만 있다** → 지워지면 양식을 다시 만들 수 없다.
- 할 일: `pipeline/rfp_template/build/` 같은 곳에 스크립트를 옮기고(원본 XHTML 은 저작권·용량 검토 후 넣거나 내려받는 방법을 적기),
  README 에 다시 만드는 명령을 적는다. `.gitignore` 허용 목록도 확인.
- 완료 기준: 새 클론에서 명령 하나로 지금과 같은 `standard.json`(표 40개, 칸 서식 포함)이 나온다. 기관명·연락처 검사(`build_template.py` 끝의 검사)가 0건.

</details>

### P1-2. 실제 Word·한글에서 눈으로 확인 — 🟡 LibreOffice 로 확인 완료, Word·한글은 남음 (2026-12-10)
- 환경: 이 노트북의 Word 2013 은 COM 으로 열면 멈춤(사용자 확인: Word 가 안 열림) → **LibreOffice 26.8 설치**(winget)로 확인.
  앱의 PDF 내려받기도 이제 LibreOffice 를 먼저 씀(`pdf_export._soffice`).
- 대상: 표준 양식 초안, HWP 양식 초안(문서 1396), HWPX 양식 초안(문서 1395). 파일·PDF·비교 그림은 로컬 `05_산출물/P1-2_Word확인/`.
- 결과
  - 세 파일 모두 LibreOffice 에서 경고 없이 열리고 PDF 변환됨(표준 44쪽·HWP 14쪽·HWPX 14쪽, 2.8~6초. 첫 실행만 28초).
  - 칸 단위 비교(LibreOffice 가 읽은 표 → HTML ↔ 표 모양 글): 병합·글·배경색·글자 색·굵기·선 종류. 표 62개, 칸 3,221개 **모두 같음**.
  - 표준 양식은 원본 XHTML(Edge 로 찍음)과 나란히 비교: 상자형 표·회색 머리글·점선·이중선·파란 머리글 모두 원본과 같음.
- **고친 것**: 표준 양식 변환이 글 없는 행을 표에서 빼서, 그 행에 걸친 행 병합 칸이 아래 칸과 겹침 →
  '< 누출금지 정보 >' 상자의 내용 11줄이 LibreOffice 에서 통째로 사라짐. 빈 행을 표에 남기도록 고치고(`xhtml_layout.py`)
  `standard.json` 다시 만듦(표 3개에 빈 행 1개씩, 장 범위 줄 번호는 그대로). 테스트 `test_viewer_empty_row_kept_in_table_not_in_lines`.
- 남은 차이(원본과 다름, P2-1 에 이미 있음): 칸 글자 가로·세로 가운데 정렬, 행 높이, 글자 크기. 장 제목은 원본의 남색 상자 대신 초안 공통 제목 모양.
- **못 한 것**
  - Word 에서 열기: 이 노트북에서는 불가. Word 전용 규칙(`tcPr`·`tcBorders` 요소 순서)은 테스트 `test_docx_cell_look` 로만 확인 → Word 되는 PC 에서 위 3개 파일을 한 번 열어 볼 것.
  - HWP·HWPX 원본 화면과 나란히 비교: LibreOffice 는 HWP 5 를 글자로 잘못 읽고(깨짐) HWPX 는 못 엶 → 한글(한컴오피스)이 있는 PC 에서 확인 필요.
    대신 원본에서 뽑은 칸 데이터와의 비교는 위처럼 모두 같음.

<details><summary>원래 지시</summary>

- 개발 환경에 Word·LibreOffice 가 없어 **구조 검사만 했다**(병합 수, 열 너비, `tcPr`/`tcBorders` 요소 순서, python-docx 로 다시 열기).
- 할 일: 표준 양식 초안 1건, HWP 양식 초안 1건, HWPX 양식 초안 1건을 Word 로 열어 원본과 나란히 비교.
  확인할 것: 파일이 경고 없이 열리는지, 병합·열 너비·배경색·점선/이중선·흰 글자, 쪽 넘김 때 표가 깨지는지, PDF 변환 결과.
- 완료 기준: 차이 목록(스크린샷)과 고친 내용. 고칠 것이 없으면 그렇게 기록.

</details>

### P1-3. 이미 등록된 문서의 표 모양 다시 만들기 — ✅ 완료 (2026-12-09)
- 결과: `manage.py rebuild_layouts [--force] [--dry-run] [--id N]`, 한 건 처리는 `store.rebuild_layout`.
  실행 결과(백업 `db.sqlite3.bak-20261209-layouts`): HWP·HWPX 1,303건 중 **갱신 4 · 이미 있음 2 · 원본 없음 1,297**.
  이미 있던 2건은 `--force` 로 다시 만들어도 같음(최신 서식). 원본 없는 1,297건은 다시 만들 수 없음 → Word 에서 '칸 | 칸' 줄 그대로.
- 원본 지우기 전 저장 확인: 원본을 지우는 것은 코드가 아니라 보안 프로그램. 자동 수집(`g2b_docs`, `korail_rfps`)은 받자마자
  `store.extract_now` 로 `.layout` 을 남기고, 화면 등록은 등록 때 `layout` 저장. 빠져 있던 수동 흐름
  (`g2b_fetch`/`korail_fetch` → `extract_text` → `import_rfps`)은 `extract_text` 가 `.layout` 도 쓰도록 고침.
- 테스트 `RebuildLayoutTests` 3개.

<details><summary>원래 지시</summary>

- 문서 1,396건 중 표 모양 글(`layout`)이 있는 것은 **2건**뿐이다. 대부분 원본 파일이 지워져 있어 다시 만들 수 없고,
  이들은 Word 에서 '칸 | 칸' 줄로 나온다(화면에 안내 있음).
- 할 일: 관리 명령(예: `manage.py rebuild_layouts [--force]`)을 만들어 원본이 남은 문서는 `layout` 을 새로 만들고,
  `텍스트/` 폴더의 `.layout` 파일도 갱신. `--force` 는 서식 추가 이전에 만든 `layout` 을 다시 만드는 용도.
  앞으로 수집할 때 원본을 지우는 단계가 있다면, 지우기 전에 `layout` 을 꼭 저장하는지 확인.
- 완료 기준: 명령 실행 결과(갱신 수·실패 수) 출력, 테스트 1개 이상.

</details>

### P2-1. 표 서식 더 살리기 — ✅ 완료 (HWPX 기준, 2026-12-10)
- 결과: 칸 키 `al`(가로 c·r)·`va`(세로 c·b)·`sz`(글자 pt), 표 키 `h`(행 최소 높이 pt, 모르는 행 0) 추가.
  원본에 있을 때만 넣고 왼쪽·양쪽·위 정렬은 Word 기본이라 넣지 않음. 출처: HWP 문단 모양(PARA_SHAPE bit 2~4)·칸 리스트 헤더
  속성 bit 21~22·CHAR_SHAPE 크기·칸 높이, HWPX `paraPr/align`·`subList@vertAlign`·`charPr@height`·`cellSz@height`,
  표준 양식 XHTML `td vertical-align`·`p text-align`·`span font-size`·`tr height`. 표를 쪽에 맞춰 줄이면 글자(7pt 아래로는 안 줄임)·높이도 같은 비율.
- `standard.json` 다시 만듦, 등록 문서 11건 `rebuild_layouts --force` (백업 `db.sqlite3.bak-20261210-layoutstyle`).
- 확인: LibreOffice 로 초안 3종 다시 비교 — 칸 3,221개 가로 정렬까지 모두 같음, PDF 로 세로 정렬·행 높이·글자 크기 눈으로 확인.
  원본 크기를 따라 쪽 수가 늘어남(표준 44→52쪽, HWP 14→17, HWPX 14→18).
- 추가(같은 날): 칸 키 `ls`(자간 pt), 표 키 `pd`(칸 안 여백 [왼, 오른, 위, 아래] pt), 칸 키 `pd`(그 칸만 다른 여백).
  HWP: CHAR_SHAPE 한글 자간(%, 오프셋 21)·표 레코드 안쪽 여백(오프셋 10). 칸 LIST_HEADER 의 여백은 언제 쓰는지 표시를 확인 못 해 쓰지 않음.
  HWPX: `charPr/spacing@hangul`·`tbl/inMargin`, `tc@hasMargin="1"` 인 칸만 `cellMargin`. 표준 양식: `span letter-spacing`
  (td 여백은 일부 칸에만 있어 넣지 않음). Word: `w:rPr/w:spacing`, `w:tblCellMar`, `w:tcMar` (요소 순서 테스트).
  원본 칸 여백(좌우 1.41pt)이 Word 기본(5.4pt)보다 좁고 자간도 좁아서, 좁은 칸에서 글이 넘어가던 것이 원본처럼 한 줄에 들어감.
  `standard.json`·등록 문서 11건 다시 만듦 (백업 `db.sqlite3.bak-20261210-spacing`), LibreOffice 칸 비교 모두 같음.
- 추가: **표 안의 표 → Word 칸 안의 표** (HWPX). 칸 키 `tb` = `[{"at": 칸 글의 줄 번호, "tbl": 안쪽 표}]`.
  칸 글 `t` 에는 지금처럼 `inner_text` 로 풀어 둠(검색·장 나누기·이름 찾기는 그대로). `t` 의 at 번째 줄부터가 안쪽 표의 `inner_text` 와 같을 때만
  Word 에서 그 줄들 대신 표를 그림(`layout.inner_tables`). 글만 아는 코드가 `t` 를 바꿔 맞지 않게 되면 표는 무시되고 줄 글로 나옴.
  - 글 바꾸기: 자리표시 채우기(`map_text` → `map_cell`)는 안쪽 표 칸에도 같은 바꾸기. 옛 이름 바꾸기(`replace_spot` → `splice_cell`)는
    안쪽 표 줄에 걸리면 안쪽 칸에서 같은 옛 이름을 하나씩 바꿔 보아 글이 맞는 것을 씀(못 맞추면 그 표만 줄 글).
  - Word: `_table(…, box=칸, avail=칸 안 너비, depth)`. 칸 안 표 뒤에 Word 가 붙이는 빈 문단에 다음 줄을 씀(빈 줄 안 생김).
    칸이 표로 시작하면 처음 빈 문단을 뺌. 깊이 3 까지.
  - 실제 HWPX 3종: 안쪽 표 20개 모두 글과 맞음(버린 것 0). 기본 양식에는 4개(나머지 4개는 새로 쓰는 '상세 요구사항' 장).
    표지 '기 술 제 안 서', 대기업 참여 하한 표, 평가등급 표 2개. LibreOffice PDF 에서 글은 한 번씩만 나옴.
  - 원본 흔적 검사(`main_template.leftovers`)가 `flat` 글만 보던 것을 저장할 JSON 전체도 보게 함(안쪽 표가 글을 한 번 더 담으므로).
  - `main.json`(`tb` 를 빼면 전과 같음), 문서 29·32·138 다시 만듦(백업 `db.sqlite3.bak-20261210-innertables`). HWP 는 원본이 없어 확인할 수 없어 줄 글 그대로.
  - 테스트 `test_inner_table_follows_text_edits`, `test_docx_inner_table`, `test_hwpx_nested_table_once` 에 `tb` 확인.
- 추가: **칸 안 부분 모양** (HWPX). 칸 키 `rn` = `[{"t", "fg"?, "b"?, "sz"?, "ls"?}]`. 칸 안 글자 모양이 둘 이상일 때만 넣고,
  이어 붙인 글이 `t` 와 같을 때만 씀(`layout.runs`). 공백뿐인 글자(run)는 모양이 없는 것으로 보고 앞에 붙이고, 같은 모양끼리는 합침(`make_runs`).
  - 실제 HWPX 3종: 모양이 섞인 칸 약 5%(304개, 모두 글과 맞음). 대부분 자간만 다름(약 230개). 지금까지는 첫 글자 자간을 칸 전체에 써서
    '◦'(−0.8pt) 다음 ' 계약체결'까지 좁혔음. 진짜 강조는 굵은 낱말 약 30개, 작은 영문 부제 '(Data Requirement)' 등 크기 약 60개, 색 2개.
  - 글 바꾸기: 자리표시 채우기(`map_cell`)는 부분마다 바꾸고, 맞지 않으면(바꿀 낱말이 두 부분에 걸침: '한국철도' + '공사') 바뀌기 전후 글 차이로
    다시 나눔(`_rebase_runs`). 바뀐 글자는 그 자리가 시작하던 부분의 모양. 옛 이름 바꾸기(`splice_cell`)는 자리로 자름(`_splice_runs`).
  - 기본 양식에는 108칸. 원본 장의 부분 모양이 모두 남음(처음에는 위의 걸친 낱말 1칸이 빠졌는데 글 차이로 다시 나누게 고침).
    `rn` 을 빼면 `main.json` 이 전과 같음. 문서 29·32·138 다시 만듦(백업 `db.sqlite3.bak-20261210-runs`).
  - 테스트 `test_hwpx_runs`, `test_runs_follow_text_edits`, `test_docx_runs`.
- 남은 것: HWP 는 디스크에 원본이 하나도 없어 확인할 수 없어 부분 모양·칸 안의 표 모두 하지 않음(줄 글·칸 첫 글자 모양 그대로).
  HWP 도 하려면 PARA_CHAR_SHAPE 의 글자 위치(제어 문자 포함 wchar 단위)를 PARA_TEXT 와 맞춰야 함. 원본이 생기면 할 것.
  밑줄·기울임은 HWPX 에도 아직 없음.
  원본에 크기가 없는 칸(뷰어 기본값)은 9pt.

<details><summary>원래 지시</summary>

지금은 칸 배경·선·글자 색·굵기(칸의 첫 글자 기준)·열 너비·병합만 옮긴다. 빠진 것:
- 칸 안 글자 **정렬**(가운데·오른쪽)과 칸의 **세로 정렬**
- **행 높이**, 칸 안 여백
- 글자 **크기**(지금은 모두 9pt), 칸 안에서 부분마다 다른 색·굵기(지금은 첫 글자 모양을 칸 전체에)
- 표 안의 표(지금은 글로 풀어 넣음)
- 원칙: 원본에 정보가 없으면 키를 넣지 않고 Word 기본값을 쓴다(지금 `bg/bd/fg/b` 와 같은 방식). `layout.py` 설명과 README 도 같이 고친다.

</details>

### P2-2. 장 나누기 정확도 — ✅ 완료 (2026-12-10)
- 측정: `manage.py check_outlines [--list]` (등록 제안요청서 1,110건, 같은 내용 문서 제외. 저장 안 함).
  완전 = 장 3개 이상 + 개요·요구사항 장 있음, 일부 = 장 3개 이상인데 개요나 요구사항 장 없음, 실패 = 장 3개 미만(표준 양식으로 대신).
  - 전: 완전 920 (82.9%) · 일부 171 · 실패 19 → 후: **완전 1,005 (90.5%)** · 일부 90 · 실패 15. 완전이던 문서가 나빠진 것 0건
    (187 은 목차 줄이 장으로 잡혀 3장이던 것이 실제 2장이라 실패로 바뀜 → 표준 양식이 맞음.
    522·794 는 붙임의 '제N장'이 섞여 완전으로 잡히던 것이 5번 이후 일부로 바뀜 → 실제로 개요 장이 없음).
- 원인별로 고친 것 (`rfpdoc.py`)
  1. **번호 없는 장 제목**(한글 문단 자동 번호는 추출 글에 번호가 안 나옴. '사업 개요' 다음 줄에 'Ⅰ'만 있기도 함):
     목차(표 칸 한 줄에 'Ⅰ. 사업 개요 1 가. … Ⅱ. …')에서 맨 윗단계 장 제목을 읽고 본문에서 제목만 있는 줄을 차례로 찾음
     (`_toc_heads`). 번호로 찾은 장보다 개요·요구사항을 더 담을 때만 씀. 문서 193·578·587·701·1386.
  2. **목차 장이 남음**: 목차에 절까지 점선·쪽 번호로 실려 목차 쪽 장 본문이 200자를 넘던 것 → 본문 줄 반 이상이 목차 줄이면 버림
     (`_toc_like`). 목차 장이 빠지거나 바뀐 문서 82건.
  3. **장 종류 낱말**(`kind_of`): 개요 '개관'·'사업소개', 제목 전체가 '일반사항'·'배경'·'목적'. 요구사항 '제안요건'·'제안요청범위'·
     '사업세부'·'세부사업'·'과업세부'·'사업수행세부'·'사업추진내용'.
  4. **요구사항 장이 둘 이상**('Ⅱ. 과업범위'·'Ⅳ. 요구사항'): 앞의 것이 아니라 제목이 가장 분명한 것을 새로 씀(`_req_rank`).
     전에는 과업범위를 새로 쓰고 요구사항 장을 원문 유지해 옛 요구사항이 새 요구사항과 함께 두 번 나옴(초안 5에서 발견).
     등록 문서 34건의 요구사항 장이 바뀜(모두 '과업범위'·'세부 사업내용' → '요구사항'·'제안요청 내용').
     초안 5의 저장된 장 종류도 고침(백업 `db.sqlite3.bak-20261210-draft5reqs`).
  5. **'제안요청 내용'과 '상세 요구사항'이 다 있음**: 요구사항 표가 있는 '상세 요구사항'을 새로 씀. 로마 숫자 장과 '제N장' 이
     둘 다 3개 이상이면 한 체계만 써서 붙임의 계약 특수조건('제1장 총칙')이 장이 되지 않게 함.
- 해 보고 뺀 것: 제목 뒤 ':' 설명 자르기('3. 사업 개요 및 범위 : 과업지시서 참고') → '1. 사업명 : …' 항목이 장으로 잡혀 완전하던
  문서 여럿이 나빠지고 사전공개 안내문도 장이 잡힘. '사업내용' 낱말 → 개요 안의 '주요 사업내용' 절 묶음이 장으로 잡힘(726·958).
- 남은 실패 15건: 제안요청서가 아닌 문서 7(의견서·사전공개 안내문·짧은 설계서) · 장이 실제 2개 2(187·888) ·
  PDF 2(번호가 제목 뒤로 뽑힘 '사업개요 1.', 42·791 → P3-1 과 같이) · 장 번호 없이 '1)' 절만 있거나 장 제목에 ':' 2(821·887, 257·366).
- 남은 일부 88건(예): 장이 원래 개요나 요구사항 없이 입찰 안내뿐(요구사항은 과업지시서에), 별지 평가표('자격의 적정성 …')나
  보안 특약 항목이 장으로 잡힘(215·407·668), 제목이 그림이라 글에 없음.
- 테스트 `OutlineTests` 4개 추가(위 1·2·3, 실제 문서 모양에서 기관명·연락처만 지움). 바꾼 코드 이전에는 4개 모두 실패.

<details><summary>원래 지시</summary>

- 쓰던 제안요청서에서 장 제목을 찾는 비율이 샘플 기준 약 87.5%. 못 찾으면(장 3개 미만) 표준 양식으로 대신하고 안내를 띄운다.
- 할 일: 못 찾은 문서를 모아 원인별로 분류(제목이 그림/글상자, 번호 체계가 특이함 등)하고 `_heads` 규칙 보강. 실제 문서로 회귀 테스트 추가.

</details>

### P2-4. 표준 양식을 2026 정보화 컨설팅 RFP 로 바꾸기 — ✅ 완료 (2026-12-10)
- 사용자 요청: 직원이 받은 2026 정보화 컨설팅 제안요청서(HWPX, 10장)를 기본 양식으로. 옛 표준 양식(2022)은 고를 수 없게 함.
- `manage.py build_main_template [--check]` → `rfp_template/main.json`(표 53개). 원본은 로컬 `99_참고자료/기본양식_원본/2제안요청서.hwpx.src`
  (담당자 실명·연락처가 있어 저장소에 넣지 않음, SHA-256 은 `build/main_template.py` 의 `SOURCE_SHA256`).
- 장: Ⅰ 사업 개요(overview) · Ⅱ 주요 현황·Ⅲ 제안요청 내용(장·절 제목만 두고 `[작성 필요: …]`, Ⅲ 사업개요는 `{사업명}`·`{사업기간}`·
  `{사업예산}`·`{계약방식}`) · Ⅳ 추진체계 및 일정(착수보고 표·예시 안내만, 원 기관 조직도 뺌) · Ⅴ 상세 요구사항(requirements) ·
  Ⅵ~Ⅹ 공통 문구. 기관명은 `{발주기관}`, 담당부서 블록은 `{담당부서}`·`{담당자}`·`{연락처}`, 원 사업 실적 조건·하도급·소기업 확인서·
  평가 배점은 `[확인 필요]`. `LEFTOVERS`(기관·사람·주소·예산·시스템 이름) 0건이어야 저장.
- `fill()` 에 `{사업예산}`(budget)·`{계약방식}`(contract_method) 추가. 원본 HWPX 를 문서 29·32·138 의 원본 폴더에 넣고 `rebuild_layouts`
  (백업 `db.sqlite3.bak-20261210-mainlayout`).
- 확인: 마법사로 만든 초안 Word → LibreOffice PDF 124쪽, Ⅲ 사업개요에 입력값이 들어감. 로컬 `05_산출물/확인_20261210/7_새표준양식(ERP컨설팅기반).*`.
- 남은 일: Word·한글에서 눈으로 확인(P1-2 와 같이). 원본 서식(별지)의 법령 개정 여부 확인.

### P2-3. HWPX 검증 늘리기 — ✅ 완료 (2026-12-10)
- 대상: 서로 다른 실제 HWPX 3종. 기본 양식 원본(문서 29·32·138), 같은 사업의 용역설계서(문서 137), 등록 안 된 제안요청서 1건(사용자 다운로드 폴더).
  원본 3종 모두 공공기관 문서라 저장소에 넣지 않음. 원본이 지워져 저장된 표 모양만 있는 HWPX 1395·1397·1400·1401 은 저장된 글만 검사함.
- 방법: `hwpx_layout` 결과와 XML 을 따로 읽은 값을 표마다 맞춰 봄. 확인한 것은 표 수, 행·열 수, 칸 수, 병합 칸이 모든 자리를 한 번씩 덮는지,
  열 너비 합 = 표 너비, 병합 칸 너비 = 그 열들 합, 칸 글 = XML 글, 일반 글의 낱말이 표 모양 글에 다 있는지. 표 328개, 칸 6,663개(안쪽 표 칸 포함).
  표 수·크기·칸 수·덮기·낱말은 처음부터 모두 맞음.
- **고친 것**
  1. **표 안의 표 글이 두 번 나옴**: 칸 문단을 `tc.iter()` 로 모아 안쪽 표의 문단이 한 번, 끝에 붙인 '│' 줄로 한 번 더 들어감.
     기본 양식(main.json) 표 7개(표지 '기 술 제 안 서', 대기업 참여 하한 표, 평가등급 표, 보안 위반 표 등)에도 있었음.
     → 칸 자기 문단만 차례로 읽고(`extract._own`), 안쪽 표는 놓인 자리에 `layout.inner_text` 로 넣음: 행마다 한 줄, 칸은 ' │ ',
     글 있는 칸이 하나인 행은 줄바꿈 유지(표지가 원본처럼 줄마다). 칸 정렬·글자 모양도 안쪽 표 문단에서 가져오지 않게 함.
     HWP 는 중복이 없었고, 표 안의 표 형식만 같이 `inner_text` 로 바꿈.
  2. **열 너비**: `layout.col_widths` 가 모르는 열이 둘 이상인 병합 칸(행 전체 제목 등)을 먼저 만나면 똑같이 나눠 정해 버림
     → 모르는 열이 가장 적은 칸부터 정함. 원본 칸 너비와 1.5pt 넘게 어긋나는 칸이 HWPX 133 → 7, 옛 표준 양식(XHTML) 478 → 4.
     예: 이의신청서 서식 [8.5, 230.1, 230.1, 11.3] → [8.5, 306.7, 153.5, 11.3]. 남은 어긋남은 원본 표의 행마다 합이 달라(466/450/410pt)
     맞출 수 없는 것. 원본 경계가 붙어 있으면 2pt 미만 열이 생기기도 하는데, Word 에서는 2pt 로 그림.
  3. **표 캡션이 사라짐**('< 추 진 일 정 >'): 표 밖 글 한 줄로 넣음. 위쪽 캡션은 표 앞, 나머지는 표 뒤. 기본 양식 Ⅳ장 일정표 앞에도 들어감.
- 다시 만든 것: `main.json`·`standard.json`. `standard.json` 은 열 너비만 바뀌었고 `build_standard_template --check` 통과.
  등록 문서 29·32·138 `rebuild_layouts --force`. 원본이 없는 1397·1400 은 저장된 글에서 중복 '│' 줄 25개만 뺌.
  그 '│' 줄의 칸 글이 같은 칸 앞 줄에 모두 있을 때만 뺐고, `텍스트/` 의 `.layout` 파일도 같이 고침.
  백업 `db.sqlite3.bak-20261210-hwpxnested`. 저장된 초안(1·2·3·5)에는 중복 없음.
- 확인: 기본 양식으로 Word 를 만들고 LibreOffice PDF 로 바꿔 봄(69쪽). 표지 칸은 문단 4개이고 PDF 에 한 번만 나옴. 이의신청서 열 너비, 일정표 캡션 확인.
- 테스트(모두 고치기 전에는 실패): `test_col_widths_fewest_unknown_first`, `test_hwpx_nested_table_once`, `test_hwpx_caption_kept`.
- 추가(같은 날): **머리글 행 반복**. HWPX `tbl@repeatHeader="1"` 이고 `tc@header="1"` 인 행이 맨 위부터 이어지면 표 키 `hd`(행 수)
  (`layout.head_rows`). 머리글 행에서 아래로 걸친 병합 칸이 있으면 그 위까지만 씀(Word 는 걸친 병합을 반복하지 못함). 모든 행이 머리글이면 넣지 않음.
  Word: 그 행들의 `w:trPr` 에 `w:tblHeader` 를 `w:trHeight` 뒤에 넣음.
  3종에서 머리글로 표시된 표 23개 모두 `hd` 가 붙음(1행 19개, 2행 4개). 머리글은 '작성목차 │ 작성방법', '평가구분 │ 평가부문 …' 같은 열 제목.
  기본 양식에는 9개가 들어감. LibreOffice PDF 로 확인: 제안서 작성목차 표가 넘어간 11~13쪽과 평가표 18쪽이 머리글 행으로 시작함.
  `main.json` 다시 만듦(`hd` 9개 말고는 같음), 문서 29·32·138 `rebuild_layouts --force`(백업 `db.sqlite3.bak-20261210-headerrows`).
  원본이 없는 문서는 다시 만들 수 없어 반복하지 않음. HWP 는 디스크에 원본이 없어 확인할 수 없어 하지 않음.
  XHTML 옛 표준 양식도 하지 않음.
  테스트 `test_hwpx_header_rows`, `test_docx_header_rows_repeat`.
- 남은 것(잘못 나오는 것은 아니고 더 살릴 수 있는 것)
  - `tbl/cellzoneList`: 칸 범위에 덮어 쓰는 칸 모양. 3종에서 일정표 1개(흰 배경)라 지금은 차이가 거의 없음.
  - 같은 문단 안에서 안쪽 표 뒤에 글이 더 있으면 그 글이 안쪽 표보다 앞에 나옴(기본 양식 1곳).
  - 검사는 `Contents/section0.xml` 만 봄. 3종 모두 구역이 하나뿐이었음.

### P3-1. PDF 양식
- PDF 는 표 구조를 읽지 않아 표 모양 글이 없다. 필요하면 pdfplumber 등의 표 추출로 `[[표]]` 를 만드는 방안 검토(정확도가 낮으면 하지 않음).

### P3-2. 테스트 시간 — ✅ 완료 (2026-12-10)
- 측정(`manage.py test pipeline --durations 60`): 전체 402개 605초. 가장 느린 60개 중 50개 남짓이 계정·회원·공유·로그인 테스트(각 4~7초).
  원인은 비밀번호 해시. Django 기본 PBKDF2(150만 번 반복)는 한 번에 약 0.3초이고, `setUp` 에서 계정을 여럿 만들고 로그인함.
- 고친 것
  1. `config/settings.py`: `manage.py test` 로 돌릴 때만 `PASSWORD_HASHERS = [MD5PasswordHasher]`. 실제 서버는 기본 PBKDF2 그대로.
     해시 알고리즘을 보는 테스트는 'pbkdf2' 낱말이 화면에 없는지 보던 `test_no_passwords_shown` 하나뿐이었음.
     해시가 바뀌면 그냥 통과해 버리므로, 저장된 해시 값과 알고리즘 머리가 화면에 없는지 보도록 바꿈.
  2. `tests_gaps.FastClusterTests`: 비교 기준인 예전 묶기 방식이 행 수의 제곱만큼 느림. 3,000행 × 3가지 → 1,000행 × 5가지 (9.1초 → 1.3초).
- 결과: **605초 → 약 50초**. 나눠 돌릴 필요가 없어져 표시는 붙이지 않음.
- 남은 것: 가장 느린 것은 기본 양식 전체(표 53개)를 Word 로 만드는 마법사 테스트 6개(각 약 5초, 합 약 30초).
  Word 만들기에서는 python-docx 의 칸 병합(`cell.merge`, 279번에 약 0.7초)과 글꼴 설정(`_font`, 약 0.5초)이 가장 큼.
  병합을 XML(gridSpan·vMerge)로 직접 쓰면 앱의 Word 내려받기도 빨라지지만 Word 요소 순서 확인이 다시 필요해 하지 않음.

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
