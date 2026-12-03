"""
조달청_나라장터 입찰공고정보서비스 (용역) 테스트 호출

- 오퍼레이션: getBidPblancListInfoServcPPSSrch02 (나라장터검색조건에 의한 입찰공고용역조회)
- 엔드포인트: https://apis.data.go.kr/1230000/ad/BidPublicInfoService02
- 조회기간: 1회 최대 7일 (2026-11-10 변경)

사용법 (PowerShell):
    # 1) 서비스키 설정: 같은 폴더의 .env 파일에  DATA_GO_KR_KEY=발급받은키  를 적거나
    $env:DATA_GO_KR_KEY = "발급받은키"
    # 2) 실행
    python bid_notice_test.py                    # 최근 7일 용역 공고
    python bid_notice_test.py --keyword ERP      # 공고명에 ERP 포함
    python bid_notice_test.py --keyword 경영지원 --info-only   # 정보화사업(infoBizYn=Y)만
    python bid_notice_test.py --end 20261130 --days 7

외부 패키지 없이 표준 라이브러리만 사용합니다.
"""
import argparse
import csv
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

BASE_URL = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService02"
OPERATION = "getBidPblancListInfoServcPPSSrch02"

HERE = Path(__file__).resolve().parent
RAW_DIR = HERE.parent / "raw" / "bid_notice"

# 화면/CSV에 보여줄 주요 필드 (필드명: 한글명)
FIELDS = {
    "bidNtceNo": "입찰공고번호",
    "bidNtceOrd": "공고차수",
    "bidNtceNm": "공고명",
    "ntceInsttNm": "공고기관",
    "dminsttNm": "수요기관",
    "bidNtceDt": "공고일시",
    "infoBizYn": "정보화사업여부",
    "srvceDivNm": "용역구분",
    "pubPrcrmntLrgClsfcNm": "공공조달대분류",
    "pubPrcrmntMidClsfcNm": "공공조달중분류",
    "pubPrcrmntClsfcNm": "공공조달분류",
    "presmptPrce": "추정가격",
    "asignBdgtAmt": "배정예산",
    "cntrctCnclsMthdNm": "계약체결방법",
    "sucsfbidMthdNm": "낙찰방법",
    "techAbltEvlRt": "기술능력평가비율",
    "bidPrceEvlRt": "입찰가격평가비율",
    "bidClseDt": "입찰마감일시",
    "bfSpecRgstNo": "사전규격등록번호",
    "orderPlanUntyNo": "발주계획통합번호",
    "ntceSpecFileNm1": "규격서파일명1",
    "ntceSpecDocUrl1": "규격서URL1",
    "bidNtceDtlUrl": "공고상세URL",
}


def load_key() -> str:
    key = os.environ.get("DATA_GO_KR_KEY", "").strip()
    env_file = HERE / ".env"
    if not key and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("DATA_GO_KR_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        sys.exit("서비스키가 없습니다. $env:DATA_GO_KR_KEY 또는 .env 파일에 DATA_GO_KR_KEY=... 를 설정하세요.")
    # 포털의 'Encoding' 키를 넣어도 이중 인코딩되지 않도록 디코딩해서 사용
    return urllib.parse.unquote(key)


def call_api(key: str, params: dict) -> dict:
    query = urllib.parse.urlencode({"serviceKey": key, **params})
    url = f"{BASE_URL}/{OPERATION}?{query}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30, context=ssl.create_default_context()) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        sys.exit(f"HTTP {e.code} 오류\n{body[:1000]}")
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        sys.exit(f"JSON이 아닌 응답(대개 인증/파라미터 오류):\n{body[:1000]}")
    if "OpenAPI_ServiceResponse" in data:  # 게이트웨이 오류 (키 미등록 등)
        sys.exit(f"API 오류: {json.dumps(data, ensure_ascii=False, indent=2)}")
    header = data.get("response", {}).get("header", {})
    if header.get("resultCode") not in ("00", None):
        sys.exit(f"API 오류: {header}")
    return data


def get_items(data: dict) -> list:
    items = data.get("response", {}).get("body", {}).get("items") or []
    if isinstance(items, dict):  # 결과가 1건이면 dict로 오는 경우 대비
        items = items.get("item", [])
    if isinstance(items, dict):
        items = [items]
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--end", help="조회 종료일 YYYYMMDD (기본: 오늘)")
    ap.add_argument("--days", type=int, default=7, help="조회 일수 (최대 7)")
    ap.add_argument("--keyword", help="공고명 검색어 (예: ERP, 경영지원)")
    ap.add_argument("--info-only", action="store_true", help="정보화사업여부=Y 만 출력")
    ap.add_argument("--max-pages", type=int, default=20)
    args = ap.parse_args()

    days = min(max(args.days, 1), 7)
    end = datetime.strptime(args.end, "%Y%m%d") if args.end else datetime.now()
    start = end - timedelta(days=days - 1)
    params = {
        "numOfRows": 100,
        "inqryDiv": 1,  # 1: 공고게시일시 기준
        "inqryBgnDt": start.strftime("%Y%m%d") + "0000",
        "inqryEndDt": end.strftime("%Y%m%d") + "2359",
        "type": "json",
    }
    if args.keyword:
        params["bidNtceNm"] = args.keyword

    key = load_key()
    all_items, total = [], None
    for page in range(1, args.max_pages + 1):
        data = call_api(key, {**params, "pageNo": page})
        body = data["response"]["body"]
        total = int(body.get("totalCount", 0))
        items = get_items(data)
        all_items.extend(items)
        print(f"  page {page}: {len(items)}건 (누적 {len(all_items)}/{total})")
        if len(all_items) >= total or not items:
            break

    # 원본 저장
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    tag = f"{params['inqryBgnDt'][:8]}_{params['inqryEndDt'][:8]}" + (f"_{args.keyword}" if args.keyword else "")
    raw_path = RAW_DIR / f"servc_{tag}.json"
    raw_path.write_text(json.dumps(all_items, ensure_ascii=False, indent=1), encoding="utf-8")

    rows = [it for it in all_items if not args.info_only or it.get("infoBizYn") == "Y"]

    # 엑셀에서 바로 열리는 CSV (utf-8-sig)
    csv_path = RAW_DIR / f"servc_{tag}{'_info' if args.info_only else ''}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(FIELDS.values())
        for it in rows:
            w.writerow([it.get(k, "") for k in FIELDS])

    info_cnt = sum(1 for it in all_items if it.get("infoBizYn") == "Y")
    print(f"\n조회기간 {params['inqryBgnDt']}~{params['inqryEndDt']}  키워드={args.keyword or '-'}")
    print(f"전체 {len(all_items)}건 / 정보화사업(infoBizYn=Y) {info_cnt}건")
    print(f"원본: {raw_path}\nCSV : {csv_path}\n")
    for it in rows[:20]:
        price = it.get("presmptPrce") or ""
        price = f"{int(float(price)):,}원" if price.replace(".", "").isdigit() else "-"
        print(f"[{it.get('infoBizYn','-')}] {it.get('bidNtceNo')}-{it.get('bidNtceOrd')}  {it.get('bidNtceNm')}")
        print(f"     {it.get('ntceInsttNm')} / 수요: {it.get('dminsttNm')} / 추정가격 {price} / {it.get('cntrctCnclsMthdNm')}")
    if len(rows) > 20:
        print(f"... 외 {len(rows) - 20}건 (CSV 참고)")


if __name__ == "__main__":
    main()
