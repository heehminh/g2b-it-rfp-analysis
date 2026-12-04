# 나라장터 정보화사업 동향 분석 · 제안요청서(RFP) 분석

공공조달 공고(나라장터 OpenAPI, 한국철도공사 전자조달)를 주기적으로 수집해 정보화사업
(ERP, 경영지원, 업무포털 중심) 동향 리포트를 만들고, 제안요청서에서 요구사항을 추출해
기관별로 비교하는 Django 프로젝트입니다.

> 이 저장소에는 **코드만** 포함됩니다. DB(`db.sqlite3`), 수집 데이터(CSV/JSON), 제안요청서 원본(HWP/PDF),
> 추출 텍스트, 리포트, 비밀값(`.env`)은 `.gitignore`로 제외됩니다.

## 폴더 구조

```
config/                 Django 설정                         ← 저장소에 포함
pipeline/               앱: 모델, 관리자 화면, 수집·추출·파싱 ← 저장소에 포함
  sources/              나라장터 API(g2b), 한국철도공사 전자조달(korail), HTTP 공통
  docs/                 텍스트 추출(extract), 요구사항 파싱(reqparse)
  management/commands/  python manage.py <명령>
  store.py              DB 저장 공통 (공고 갱신, 사업 묶기, 첨부 등록, 요구사항 저장)
01_데이터수집/raw/      API 원본 데이터 (로컬 전용)
03_RFP수집/             제안요청서 원본·텍스트, RFP_수집목록.csv (로컬 전용)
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
4. `.env.example`을 `.env`로 복사하고 `DATA_GO_KR_KEY`, `DJANGO_SECRET_KEY` 입력
5. DB 만들기와 관리자 계정
   ```powershell
   .venv\Scripts\python manage.py migrate
   .venv\Scripts\python manage.py createsuperuser
   ```

## 화면

```powershell
.venv\Scripts\python manage.py runserver      # http://127.0.0.1:8000/admin/
```
사업·공고·첨부·요구사항 조회, 기능 태그 검수, 실행 기록 확인. 지금은 이 PC에서만 사용합니다.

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
