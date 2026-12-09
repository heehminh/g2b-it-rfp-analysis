# 나라장터 정보화사업 동향 분석 · 제안요청서(RFP) 분석

공공조달 공고(나라장터 OpenAPI, 한국철도공사 전자조달)를 주기적으로 수집해 정보화사업
(ERP, 경영지원, 업무포털 중심) 동향 리포트를 만들고, 제안요청서에서 요구사항을 추출해
기관별로 비교하는 Django 프로젝트입니다. 직원이 쓰는 검색·제안요청서 등록·초안 작성 화면도 들어 있습니다.

> 이 저장소에는 **코드만** 포함됩니다. DB(`db.sqlite3`), 수집 데이터(CSV/JSON), 제안요청서 원본(HWP/PDF),
> 추출 텍스트, 리포트, 비밀값(`.env`)은 `.gitignore`로 제외됩니다. 직원이 작성한 초안도 DB에만 저장되므로 저장소에 들어가지 않습니다.

## 폴더 구조

```
config/                 Django 설정                         ← 저장소에 포함
pipeline/               앱: 모델, 화면, 수집·추출·파싱       ← 저장소에 포함
  views.py, forms.py    직원용 화면 (검색, 등록, 초안 작성)
  drafting.py           초안 작성 도우미 (평소 말투 → 제안요청서 문장, 점검. 규칙 기반, 외부 AI 없음)
  style.py              문체 기준 (참고 제안요청서의 말투·고유번호·글머리 학습, 비슷한 문장 찾기)
  templates/, static/   화면 템플릿, CSS (외부 CDN 없음)
  sources/              나라장터 API(g2b), 한국철도공사 전자조달(korail), HTTP 공통
  docs/                 텍스트 추출(extract), 요구사항 파싱(reqparse)
  management/commands/  python manage.py <명령>
  store.py              DB 저장 공통 (공고 갱신, 사업 묶기, 첨부 등록, 요구사항 저장)
01_데이터수집/raw/      API 원본 데이터 (로컬 전용)
03_RFP수집/             제안요청서 원본·텍스트, RFP_수집목록.csv, 직접등록/ (로컬 전용)
04_요구사항분석/        요구사항 CSV (로컬 전용)
05_산출물/              리포트, 제안요청서 초안 (로컬 전용)
99_참고자료/            API 명세, 지침, 가이드 (로컬 전용)
```

## 준비 (Windows PowerShell)

1. Python 3.12 이상
2. 가상환경과 패키지
   ```powershell
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
3. [공공데이터포털](https://www.data.go.kr)에서 아래 API 활용신청 후 인증키 발급
   - 조달청_나라장터 입찰공고정보서비스 (15129394)
   - 조달청_나라장터 사전규격정보서비스 (15129437)
4. `.env.example`을 `.env`로 복사하고 `DATA_GO_KR_KEY`, `DJANGO_SECRET_KEY` 입력.
   `OUR_ORG`(우리 기관 이름)를 적어 두면 초안 점검에서 우리 기관 이름은 '다른 기관 이름' 경고에서 빠집니다.
   `STYLE_REF`(초안 문체 기준, 예: `notice:<공고번호>` 또는 `org:<기관명>`)는 새 초안의 기본값입니다
5. DB 만들기와 관리자 계정
   ```powershell
   .venv\Scripts\python manage.py migrate
   .venv\Scripts\python manage.py createsuperuser
   ```

## 화면

```powershell
.venv\Scripts\python manage.py runserver      # http://127.0.0.1:8010/
```
지금은 이 PC에서만 사용합니다. 모든 화면은 로그인이 필요합니다.
직원은 로그인 화면의 '가입 신청'으로 계정을 신청하고, 관리자가 '관리 → 가입 승인'(`/members/approvals/`)에서 승인하면 로그인할 수 있습니다. 로그인 이름은 사번이고, 가입할 때 사번·이름은 필수, 부서는 선택입니다.
승인 대기 건수는 관리자 홈 화면에 표시됩니다.

| 화면 | 주소 | 내용 |
|---|---|---|
| 검색 | `/search/` | 요구사항(명칭·정의·세부내용, 분류별) 검색, 제안요청서 원문 전체 검색 |
| 사업 목록 | `/projects/` | 사업별 공고·첨부·요구사항, 문서 원문 보기 |
| 제안요청서 등록 | `/upload/` | 수집되지 않은 제안요청서(HWP·HWPX·PDF)를 올리면 텍스트 추출 → 요구사항 파싱 → 검색에 반영 |
| 초안 작성 | `/drafts/` | 필수값(*: 분류·요구사항 이름)을 넣으면 정의·산출정보·세부내용을 타자 치듯 자동으로 채우고, DB 전체에서 비슷한 요구사항의 세부내용 항목을 체크 목록으로 보여 줌. 평소 말투로 쓴 '하고 싶은 것'은 문체 기준의 문장으로 바꿈. 요구사항 표로 복사·Excel 저장 |
| 마이페이지 | `/me/` | 내 정보(이름·부서·이메일) 수정, 비밀번호 바꾸기(`/me/password/`), 내가 쓴·공유받은 초안 |
| 회원 관리 | `/members/`, `/members/approvals/` | 관리자(staff)만. 가입 신청 승인·거절(승인하면 바로 로그인, 거절하면 신청을 지움), 회원 조회(사번·이름·부서 검색, 사용 중·승인 대기·정지 보기, 가입일·마지막 로그인·초안 수) |
| 관리 | `/members/`(회원 목록·상세), `/manage/tags/`(기능 태그 검수), `/manage/runs/`(실행 기록) | 관리자(staff)만. 회원 상세에서 계정 정지·해제, 관리자 지정(최고 관리자만), 사번·이름·이메일 수정, 비밀번호 정하기. 사업 화면에서 사업 정보·요구사항 수정/삭제 |

Django 관리자 화면(`/admin/`)은 쓰지 않습니다(주소 자체를 없앴습니다). 첫 관리자 계정만 `python manage.py createsuperuser`로 만들고, 그 뒤 모든 관리는 위 화면에서 합니다.
계정은 지우지 않고 정지합니다(작성자를 지우면 그 사람의 초안과 공유가 같이 사라지기 때문). 승인 전 신청만 거절하면서 지울 수 있습니다.

제안요청서 등록
- 공고번호를 적으면(나라장터 `R26BK…`, `R26BD…`, 한국철도공사 `0000000-00`) 나중에 같은 공고를 자동 수집해도 중복되지 않습니다.
- 이미 등록된 파일(내용이 같은 파일)은 건너뜁니다. 원본 파일이 보안 프로그램 등으로 지워져도 추출한 텍스트는 DB에 남습니다.
- 파일은 한 번에 10개, 1개당 50MB까지 올릴 수 있습니다.

초안 작성
- 외부 AI 없이 규칙으로 문장을 바꿉니다. 예: "결재 올리면 폰으로 알림 가게 해줘" → "결재 상신 시 모바일로 알림을 발송하여야 함".
  규칙에 맞지 않는 말(부정문, 복잡한 절 등)은 바꾸지 않고 알려 주며, 대신 참고 제안요청서의 비슷한 문장을 골라 넣을 수 있습니다.
  바뀐 문장은 제안이며, 직접 고친 세부내용은 다시 저장해도 덮어쓰지 않습니다.
- 문체 기준: DB에 있는 제안요청서 1건(또는 기관 전체)에서 끝맺음(~하여야 함 / ~할 것 / 명사형 등), 글머리, 고유번호 접두어
  (예: 기능 요구사항 FUN-001), 항목 이름 라벨, 자주 쓰는 단어(연계/연동 등)를 뽑아 그대로 따릅니다.
- 점검: 측정하기 어려운 표현(최신, 신속한 등), 다른 기관 이름이 남아 있는지
- 초안은 작성자 본인만 볼 수 있습니다. 결과는 화면의 '요구사항 표 복사' → 한글에 붙여넣기를 기본으로 하고, Excel 내려받기도 됩니다.

## 명령

모두 저장소 루트에서 `.venv\Scripts\python manage.py <명령>` 으로 실행합니다.

| 명령 | 기능 |
|---|---|
| `g2b_collect` | 나라장터 입찰공고(용역)·사전규격(용역) 중 정보화사업을 DB에 모음 (공공조달분류 'ICT 서비스'·SW사업 여부·세부품명·사업명 키워드). 구간(입찰 7일, 사전규격 30일)별로 받고 이미 받은 구간은 건너뛰어 이어 받음. 하루 호출 한도에 걸리면 멈췄다가 다음 실행에 이어서. 담당자 개인정보는 저장하지 않음 |
| `g2b_docs` | DB에 모은 나라장터 공고 중 중점 분야(ERP·경영지원·업무포털·정보계, 정보시스템 구축·컨설팅) 건의 제안요청서·과업지시서만 받아 바로 텍스트 추출 → 요구사항 저장 (`--limit` 건씩, 최근 공고부터, 같은 사업은 한 번만) |
| `collect_daily` | 매일 자동 수집: `g2b_collect` → `korail_rfps`(최근 60일) → `g2b_docs`(하루 20건) → `hot_terms`(IT 뉴스에서 업계 동향 용어 갱신). 한 단계가 실패해도 다음 단계 진행, 이미 실행 중이면 건너뜀. 기록은 관리 화면 '실행 기록'(`/manage/runs/`)(작업 daily)과 `05_산출물/logs/daily_YYYYMMDD.log` |
| `schedule_task` | Windows 작업 스케줄러에 `collect_daily` 매일 실행 등록(`--install [--time HH:MM]`)·확인(`--status`)·지금 실행(`--run-now`)·삭제(`--remove`) |
| `hot_terms` | 업계 동향 기술 용어 가져오기: IT 뉴스 RSS(전자신문·ZDNet Korea·ITWorld)에서 RAG·피지컬 AI 같은 용어를 뽑아 DB에 반영 (`--dry-run`). `--report [--csv]` 는 업계 동향 용어가 나온 제안요청서·사업을 출력. 화면은 '업계 동향 용어'(`/trends/`), 잡음은 관리 화면 '업계 동향 용어'(`/manage/hot-terms/`)에서 상태를 '제외'로 |
| `trend_keywords` | 동향 키워드 집계: IT 용어 사전(RAG·피지컬 AI·생성형 AI 등, 별칭 포함)의 용어가 사업(사업명·공고명·요구사항)에 몇 건 나오는지 월별/연별로 셈 (`--by year`, `--top N`, `--csv`). 용어 추가는 `99_참고자료/IT용어사전.csv` 에 `용어,별칭1|별칭2,분류` |
| `import_rfps` | `03_RFP수집/RFP_수집목록.csv`의 제안요청서 폴더를 DB에 적재 (사업 묶기, 같은 내용 문서 표시, 요구사항 파싱). 여러 번 실행해도 중복 없음 |
| `g2b_search` | 나라장터 입찰공고(7일 단위)·사전규격(90일 단위) 기간 검색 → `01_데이터수집/raw/search/` JSON·CSV |
| `g2b_fetch` | 나라장터 사전규격(`--prespec`)·입찰공고(`--bid`) 1건의 첨부 다운로드 |
| `korail_fetch` | 한국철도공사 전자조달 용역 입찰공고(`--bid`)·사전공개(`--prespec`) 상세 + 첨부 다운로드 |
| `extract_text` | HWP/HWPX/PDF 본문 텍스트 추출 (HWP·HWPX 표 셀은 `│`로 구분, PDF는 페이지 단위) |
| `parse_reqs` | 제안요청서 텍스트에서 요구사항 표를 뽑아 개수 확인·CSV 저장 |
| `korail_rfps` | 한국철도공사 전자조달 '사전공개 > 제안요청서' 목록에서 정보화 관련 건을 골라 다운로드 → 텍스트 추출 → DB 등록 (한 건씩 끝내고 다음 건, 이미 받은 건은 건너뜀, 담당자 정보는 저장하지 않음) |

```powershell
# 최근 7일 용역 공고·사전규격 중 사업명에 ERP 포함
.venv\Scripts\python manage.py g2b_search --name ERP

# 사전규격 첨부 다운로드 → 텍스트 추출 → 요구사항 확인
.venv\Scripts\python manage.py g2b_fetch --prespec <사전규격등록번호> --name ERP --begin 20261127 --end 20261203 --out "03_RFP수집/타기관/<연도>_<기관>_<사업명>"
.venv\Scripts\python manage.py extract_text "03_RFP수집/타기관/<폴더>/원본" "03_RFP수집/타기관/<폴더>/텍스트"
.venv\Scripts\python manage.py parse_reqs "03_RFP수집/타기관/<폴더>/텍스트/<제안요청서>.txt"

# RFP_수집목록.csv 에 한 줄 추가한 뒤 DB 반영
.venv\Scripts\python manage.py import_rfps

# 나라장터 정보화사업 모으기 (처음엔 2025-01-01부터, 이후엔 같은 명령으로 새 공고만)
.venv\Scripts\python manage.py g2b_collect
.venv\Scripts\python manage.py g2b_collect --dry-run          # 받을 구간·예상 호출 수만
# 중점 분야 공고의 제안요청서 받기 (한 번에 20건씩)
.venv\Scripts\python manage.py g2b_docs --list-only
.venv\Scripts\python manage.py g2b_docs --limit 20

# 테스트
.venv\Scripts\python manage.py test pipeline
```

동향 리포트의 '주시 기술 용어' 칸은 이 IT 용어 사전(업계 동향 용어 DB, 아직 없으면 기본 사전)에서 가져오고, 요구사항 명칭·정의·세부내용에서 찾습니다. `report_words.txt` 의 `[watch]` 는 더 쓰지 않습니다(`[common]`·`[alias]` 는 그대로).

## 매일 자동 수집

```powershell
.venv\Scripts\python manage.py collect_daily                  # 지금 한 번 (화면에 진행 상황)
.venv\Scripts\python manage.py schedule_task --install        # 매일 07:30 실행 등록 (--time 12:10 처럼 바꿀 수 있음)
.venv\Scripts\python manage.py schedule_task --status         # 마지막 실행 시각·결과·다음 실행
.venv\Scripts\python manage.py schedule_task --remove         # 등록 삭제
```

- 작업 스케줄러가 창 없이(`pythonw`) `run_daily.py` 를 실행합니다. 현재 Windows 사용자로, 로그인해 있을 때만 실행하며 비밀번호를 저장하지 않습니다.
- PC가 꺼져 있어 시간을 놓치면 켜진 뒤 바로 실행합니다. 나라장터 공고는 받은 구간을 건너뛰므로 며칠 빠져도 다음 실행에서 이어 받습니다.
- 결과: 첫 화면 '자동 수집' 줄, 관리 화면 '실행 기록'(`/manage/runs/`), `05_산출물/logs/daily_YYYYMMDD.log`(60일 보관). 로그를 열기 전 오류는 `05_산출물/logs/daily_error.log`.
- 제안요청서를 더 빨리 채우려면 `collect_daily --docs-limit 50` 또는 `g2b_docs --limit 50` 을 따로 실행합니다.

## 집계 원칙

- 공고가 아니라 **사업 단위**로 셉니다. 사전규격번호로 연결되거나, 기관 + 사업명(재공고·긴급·n차공고 표기 제거)이 같으면 같은 사업입니다.
- 사업의 **최초 확인일**(묶인 공고 중 가장 이른 게시일)을 집계 기준일로 씁니다.
- 재공고 등으로 **내용이 같은 문서**(SHA-256 동일)는 요구사항을 한 번만 셉니다.

## 참고

- 입찰공고 API는 1회 조회기간이 최대 7일입니다 (2026-11-10 변경).
- 정보화사업여부(`infoBizYn`), SW사업대상여부(`swBizObjYn`)는 누락이 많아 키워드 검색을 기본으로 합니다.
- 요구사항 표 양식 세 가지를 지원합니다.
  - A: `요구사항 분류 │ … │ 고유번호 │ SFR-001 │ 요구사항 명칭 │ … │ 세부 내용`
  - B: `고유번호 │ MAR-001 │ 요구사항 명 │ … │ 세부내용` (분류 칸 없음 → ID 앞 3글자를 분류로 사용)
  - C: PDF 추출 텍스트처럼 표 구분선 없이 `요구사항 분류 …` / `요구사항 고유번호 …` 가 줄 단위로 나오는 형태
  - 항목명 앞에 ①②③ 번호가 붙는 변형, 글머리표 `❍ ○ ■ ◦ •` 지원
- 자체 전자조달시스템을 쓰는 기관(예: 한국철도공사 본사)은 나라장터 API에 공고가 거의 없습니다.
  한국철도공사는 `korail_fetch`로 ebid.korail.com 에서 직접 받습니다. 공식 OpenAPI가 아니므로 소량만, 간격을 두고 사용합니다.

## 초안 같이 쓰기

- 초안 화면의 **같이 쓰기 설정**(작성자만)에서 승인된 계정을 **편집자**(요구사항 추가·수정·삭제, 초안 정보 수정) 또는 **보기 전용**으로 추가합니다. 작성자를 포함해 최대 4명이며 `config/settings.py`의 `DRAFT_MAX_PARTICIPANTS`로 바꿉니다.
- 같은 요구사항을 두 사람이 고치면 나중에 저장하는 사람에게 충돌 확인 화면이 나옵니다(입력한 글은 그대로 남고, 확인 후 다시 저장하면 덮어씀).
- 화면은 5초마다 `drafts/<번호>/live/`를 불러 '지금 같이 보는 사람'과 바뀐 내용을 알립니다. 접속 표시는 DB가 아니라 캐시(기본: 서버 프로세스 메모리)에 둡니다. 서버를 여러 프로세스로 돌리면 공유 캐시(`CACHES`)를 설정해야 합니다.
- 새 DB 열(`DraftMember`, `DraftItem.rev`)이 있으므로 업데이트 뒤 `python manage.py migrate`가 필요합니다. 자동 수집(`g2b_collect`)이 DB에 쓰는 중이면 끝난 뒤에 실행하세요.
