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
  drafting.py           초안 작성 도우미 (규칙 기반 문장 변환·점검, 외부 AI 없음)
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
   `OUR_ORG`(우리 기관 이름)를 적어 두면 초안 점검에서 우리 기관 이름은 '다른 기관 이름' 경고에서 빠집니다
5. DB 만들기와 관리자 계정
   ```powershell
   .venv\Scripts\python manage.py migrate
   .venv\Scripts\python manage.py createsuperuser
   ```

## 화면

```powershell
.venv\Scripts\python manage.py runserver      # http://127.0.0.1:8000/
```
지금은 이 PC에서만 사용합니다. 모든 화면은 로그인이 필요합니다. 직원 계정은 관리자 화면(`/admin/` → 사용자)에서 만듭니다.

| 화면 | 주소 | 내용 |
|---|---|---|
| 검색 | `/search/` | 요구사항(명칭·정의·세부내용, 분류별) 검색, 제안요청서 원문 전체 검색 |
| 사업 목록 | `/projects/` | 사업별 공고·첨부·요구사항, 문서 원문 보기 |
| 제안요청서 등록 | `/upload/` | 수집되지 않은 제안요청서(HWP·HWPX·PDF)를 올리면 텍스트 추출 → 요구사항 파싱 → 검색에 반영 |
| 초안 작성 | `/drafts/` | 요구사항을 짧은 구절로 입력하면 "~하여야 함" 문장으로 바꾸고, 제안요청서 요구사항 표로 복사·Excel 저장 |
| 관리자 | `/admin/` | 사업·공고·첨부·요구사항 수정, 기능 태그 검수, 실행 기록, 계정 관리 (staff만) |

제안요청서 등록
- 공고번호를 적으면(나라장터 `R26BK…`, `R26BD…`, 한국철도공사 `0000000-00`) 나중에 같은 공고를 자동 수집해도 중복되지 않습니다.
- 이미 등록된 파일(내용이 같은 파일)은 건너뜁니다. 원본 파일이 보안 프로그램 등으로 지워져도 추출한 텍스트는 DB에 남습니다.
- 파일은 한 번에 10개, 1개당 50MB까지 올릴 수 있습니다.

초안 작성
- 외부 AI 없이 규칙으로 문장을 바꿉니다. 규칙에 맞지 않는 구절은 바꾸지 않고 알려 줍니다. 바뀐 문장은 제안이며, 직접 고친 세부내용은 다시 저장해도 덮어쓰지 않습니다.
- 점검: 측정하기 어려운 표현(최신, 신속한 등), 다른 기관 이름이 남아 있는지
- 초안은 작성자 본인만 볼 수 있습니다. 결과는 화면의 '요구사항 표 복사' → 한글에 붙여넣기를 기본으로 하고, Excel 내려받기도 됩니다.

## 명령

모두 저장소 루트에서 `.venv\Scripts\python manage.py <명령>` 으로 실행합니다.

| 명령 | 기능 |
|---|---|
| `import_rfps` | `03_RFP수집/RFP_수집목록.csv`의 제안요청서 폴더를 DB에 적재 (사업 묶기, 같은 내용 문서 표시, 요구사항 파싱). 여러 번 실행해도 중복 없음 |
| `g2b_search` | 나라장터 입찰공고(7일 단위)·사전규격(90일 단위) 기간 검색 → `01_데이터수집/raw/search/` JSON·CSV |
| `g2b_fetch` | 나라장터 사전규격(`--prespec`)·입찰공고(`--bid`) 1건의 첨부 다운로드 |
| `korail_fetch` | 한국철도공사 전자조달 용역 입찰공고(`--bid`)·사전공개(`--prespec`) 상세 + 첨부 다운로드 |
| `extract_text` | HWP/HWPX/PDF 본문 텍스트 추출 (HWP·HWPX 표 셀은 `│`로 구분, PDF는 페이지 단위) |
| `parse_reqs` | 제안요청서 텍스트에서 요구사항 표를 뽑아 개수 확인·CSV 저장 |

```powershell
# 최근 7일 용역 공고·사전규격 중 사업명에 ERP 포함
.venv\Scripts\python manage.py g2b_search --name ERP

# 사전규격 첨부 다운로드 → 텍스트 추출 → 요구사항 확인
.venv\Scripts\python manage.py g2b_fetch --prespec <사전규격등록번호> --name ERP --begin 20261127 --end 20261203 --out "03_RFP수집/타기관/<연도>_<기관>_<사업명>"
.venv\Scripts\python manage.py extract_text "03_RFP수집/타기관/<폴더>/원본" "03_RFP수집/타기관/<폴더>/텍스트"
.venv\Scripts\python manage.py parse_reqs "03_RFP수집/타기관/<폴더>/텍스트/<제안요청서>.txt"

# RFP_수집목록.csv 에 한 줄 추가한 뒤 DB 반영
.venv\Scripts\python manage.py import_rfps

# 테스트
.venv\Scripts\python manage.py test pipeline
```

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
