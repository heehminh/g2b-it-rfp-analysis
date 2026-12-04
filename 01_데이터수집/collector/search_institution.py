"""
기관명/공고명 조건으로 입찰공고(용역)·사전규격(용역)을 장기간 검색

- 입찰공고: 조회기간 1회 최대 7일 → 7일 단위로 반복
- 사전규격: 장기간 조회가 되므로 기본 90일 단위로 반복

사용 예:
    python search_institution.py --dminstt 한국철도공사 --begin 20250101 --end 20261203
    python search_institution.py --ntce-name 코레일 --begin 20250101 --end 20261203 --api bid

결과: ../raw/institution/<태그>_bid.csv, <태그>_prespec.csv (+ JSON 원본)
"""
import argparse
import csv
import json
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "raw" / "institution"
CTX = ssl.create_default_context()
UA = {"User-Agent": "Mozilla/5.0"}
BID = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService02/getBidPblancListInfoServcPPSSrch02"
PRE = "https://apis.data.go.kr/1230000/ao/HrcspSsstndrdInfoService/getPublicPrcureThngInfoServcPPSSrch"

BID_COLS = {
    "bidNtceNo": "입찰공고번호", "bidNtceOrd": "차수", "bidNtceDt": "공고일시", "bidNtceNm": "공고명",
    "ntceInsttNm": "공고기관", "dminsttNm": "수요기관", "infoBizYn": "정보화사업여부",
    "presmptPrce": "추정가격", "asignBdgtAmt": "배정예산", "cntrctCnclsMthdNm": "계약방법",
    "bfSpecRgstNo": "사전규격번호", "ntceSpecFileNm1": "규격서파일명1", "bidNtceDtlUrl": "상세URL",
}
PRE_COLS = {
    "bfSpecRgstNo": "사전규격번호", "rcptDt": "접수일시", "prdctClsfcNoNm": "사업명",
    "orderInsttNm": "발주기관", "rlDminsttNm": "실수요기관", "swBizObjYn": "SW사업여부",
    "asignBdgtAmt": "배정예산", "opninRgstClseDt": "의견마감", "bidNtceNoList": "입찰공고번호",
    "specDocFileUrl1": "규격문서URL1",
}


def load_key():
    for line in (HERE / ".env").read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("DATA_GO_KR_KEY="):
            return urllib.parse.unquote(line.split("=", 1)[1].strip().strip('"').strip("'"))
    sys.exit(".env 에 DATA_GO_KR_KEY 가 없습니다.")


def call(key, url, params):
    items, page = [], 1
    while True:
        q = urllib.parse.urlencode({"serviceKey": key, "pageNo": page, "numOfRows": 100, "type": "json", **params})
        for attempt in range(3):
            try:
                body = urllib.request.urlopen(urllib.request.Request(f"{url}?{q}", headers=UA), timeout=30, context=CTX).read().decode()
                break
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt == 2:
                    raise
                time.sleep(2)
        d = json.loads(body)
        if "response" not in d:
            raise RuntimeError(body[:300])
        h = d["response"]["header"]
        if h.get("resultCode") != "00":
            raise RuntimeError(str(h))
        b = d["response"]["body"]
        got = b.get("items") or []
        if isinstance(got, dict):
            got = got.get("item", [])
        if isinstance(got, dict):
            got = [got]
        items += got
        if len(items) >= int(b.get("totalCount", 0)) or not got:
            return items
        page += 1


def windows(begin, end, days):
    s = begin
    while s <= end:
        e = min(s + timedelta(days=days - 1), end)
        yield s, e
        s = e + timedelta(days=1)


def save(rows, cols, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_suffix(".json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(path.with_suffix(".csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(cols.values())
        for r in rows:
            w.writerow([r.get(k, "") for k in cols])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dminstt", help="수요기관명")
    ap.add_argument("--ntce-instt", help="공고기관명")
    ap.add_argument("--ntce-name", help="공고명(사업명) 키워드")
    ap.add_argument("--begin", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--api", choices=["bid", "prespec", "both"], default="both")
    ap.add_argument("--prespec-days", type=int, default=90)
    ap.add_argument("--tag", help="결과 파일 이름 앞부분")
    a = ap.parse_args()
    if not (a.dminstt or a.ntce_instt or a.ntce_name):
        sys.exit("--dminstt / --ntce-instt / --ntce-name 중 하나는 필요합니다.")

    key = load_key()
    begin, end = datetime.strptime(a.begin, "%Y%m%d"), datetime.strptime(a.end, "%Y%m%d")
    tag = a.tag or "_".join(x for x in [a.dminstt, a.ntce_instt, a.ntce_name] if x) + f"_{a.begin}_{a.end}"

    if a.api in ("bid", "both"):
        p = {}
        if a.dminstt: p["dminsttNm"] = a.dminstt
        if a.ntce_instt: p["ntceInsttNm"] = a.ntce_instt
        if a.ntce_name: p["bidNtceNm"] = a.ntce_name
        rows, seen, n = [], set(), 0
        for s, e in windows(begin, end, 7):
            got = call(key, BID, {"inqryDiv": 1, "inqryBgnDt": s.strftime("%Y%m%d") + "0000", "inqryEndDt": e.strftime("%Y%m%d") + "2359", **p})
            n += 1
            for r in got:
                k = (r.get("bidNtceNo"), r.get("bidNtceOrd"))
                if k not in seen:
                    seen.add(k); rows.append(r)
            time.sleep(0.1)
        rows.sort(key=lambda r: r.get("bidNtceDt", ""), reverse=True)
        save(rows, BID_COLS, OUT / f"{tag}_bid")
        print(f"[입찰공고] {n}회 호출, {len(rows)}건 → {OUT / (tag + '_bid.csv')}")

    if a.api in ("prespec", "both"):
        p = {}
        if a.dminstt: p["dminsttNm"] = a.dminstt
        if a.ntce_instt: p["ntceInsttNm"] = a.ntce_instt
        if a.ntce_name: p["prdctClsfcNoNm"] = a.ntce_name
        rows, seen, n = [], set(), 0
        for s, e in windows(begin, end, a.prespec_days):
            got = call(key, PRE, {"inqryDiv": 1, "inqryBgnDt": s.strftime("%Y%m%d") + "0000", "inqryEndDt": e.strftime("%Y%m%d") + "2359", **p})
            n += 1
            for r in got:
                if r.get("bfSpecRgstNo") not in seen:
                    seen.add(r.get("bfSpecRgstNo")); rows.append(r)
            time.sleep(0.1)
        rows.sort(key=lambda r: r.get("rcptDt", ""), reverse=True)
        save(rows, PRE_COLS, OUT / f"{tag}_prespec")
        print(f"[사전규격] {n}회 호출, {len(rows)}건 → {OUT / (tag + '_prespec.csv')}")


if __name__ == "__main__":
    main()
