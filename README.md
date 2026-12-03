# 나라장터 정보화사업 동향 분석 · 제안요청서(RFP) 분석

조달청 나라장터 공공데이터 OpenAPI로 정보화사업(ERP, 경영지원, 업무포털 등) 공고를 수집하고,
첨부된 제안요청서에서 요구사항을 추출해 기관별로 비교하기 위한 스크립트 모음입니다.

> 이 저장소에는 **코드만** 포함됩니다. 수집한 데이터(CSV/JSON), 제안요청서 원본(HWP/PDF),
> 추출 텍스트, API 키(`.env`)는 `.gitignore`로 제외됩니다.

## 폴더 구조

```
00_과제관리/            과제 지시사항, 일정, 보고 (로컬 전용)
01_데이터수집/
  collector/            수집·추출 스크립트  ← 저장소에 포함
  raw/                  API 원본 데이터 (로컬 전용)
02_동향분석/            정제 데이터, 분석 결과 (로컬 전용)
03_RFP수집/             제안요청서 원본·텍스트 (로컬 전용)
04_요구사항분석/        요구사항 CSV, 비교표 (로컬 전용)
05_산출물/              보고서, 제안요청서 초안 (로컬 전용)
99_참고자료/            API 명세, 지침, 가이드 (로컬 전용)
```

## 준비

1. Python 3.12 이상
2. 패키지 설치
   ```bash
   pip install -r requirements.txt
   ```
3. [공공데이터포털](https://www.data.go.kr)에서 아래 API 활용신청 후 인증키 발급
   - 조달청_나라장터 입찰공고정보서비스 (15129394)
   - 조달청_나라장터 사전규격정보서비스 (15129437)
4. `01_데이터수집/collector/.env.example`을 `.env`로 복사하고 인증키 입력
   ```
   DATA_GO_KR_KEY=발급받은_인증키
   ```

## 스크립트

모두 `01_데이터수집/collector/`에서 실행합니다.

| 스크립트 | 기능 |
|---|---|
| `bid_notice_test.py` | 입찰공고(용역) 검색 → `raw/bid_notice/`에 JSON·CSV 저장 |
| `fetch_prespec_docs.py` | 사전규격 1건 조회 + 규격문서(제안요청서 등) 다운로드 |
| `extract_text.py` | HWP/HWPX 본문 텍스트 추출 (표 셀은 `│`로 구분) |
| `parse_requirements.py` | 제안요청서 텍스트에서 상세 요구사항 표를 CSV로 정리 |

```bash
# 최근 7일 용역 공고 중 공고명에 ERP 포함
python bid_notice_test.py --keyword ERP

# 사전규격 규격문서 다운로드
python fetch_prespec_docs.py --no <사전규격등록번호> --keyword ERP --begin 20261127 --end 20261203 \
    --out "../../03_RFP수집/타기관/<연도>_<기관>_<사업명>"

# 텍스트 추출 → 요구사항 CSV
python -I extract_text.py "<원본폴더>" "<텍스트폴더>"
python -I parse_requirements.py "<제안요청서.txt>" "../../04_요구사항분석/요구사항_<연도>_<기관>.csv" --org "<기관>" --biz "<사업명>"
```

## 참고

- 입찰공고 API는 1회 조회기간이 최대 7일입니다 (2026-11-10 변경).
- 정보화사업여부(`infoBizYn`), SW사업대상여부(`swBizObjYn`)는 누락이 많아 키워드 검색을 기본으로 합니다.
- `parse_requirements.py`는 공공 제안요청서 표준 양식(요구사항 분류/고유번호/명칭/정의/세부 내용)을 전제로 합니다.
