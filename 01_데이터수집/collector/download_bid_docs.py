"""
입찰공고(용역) 1건의 공고규격서(ntceSpecDocUrl1~10) 다운로드

search_institution.py / bid_notice_test.py 가 저장한 JSON 에서 공고를 찾아 첨부를 받습니다.

사용 예:
    python download_bid_docs.py --json ../raw/institution/KORAIL_name_코레일_bid.json \
        --no R26BK01352298 --out "../../03_RFP수집/타기관/2026_코레일테크_정보시스템통합유지관리"
"""
import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

from fetch_prespec_docs import CTX, UA, filename_from_headers, safe_name

HERE = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True)
    ap.add_argument("--no", required=True, help="입찰공고번호")
    ap.add_argument("--ord", help="공고차수 (없으면 가장 큰 차수)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    rows = json.loads(Path(a.json).read_text(encoding="utf-8"))
    hits = [r for r in rows if r.get("bidNtceNo") == a.no and (not a.ord or r.get("bidNtceOrd") == a.ord)]
    if not hits:
        sys.exit(f"{a.no} 를 {a.json} 에서 찾지 못했습니다.")
    it = max(hits, key=lambda r: r.get("bidNtceOrd", ""))

    out = Path(a.out) if Path(a.out).is_absolute() else (HERE / a.out).resolve()
    (out / "원본").mkdir(parents=True, exist_ok=True)
    (out / "meta.json").write_text(json.dumps(it, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[{it['bidNtceNo']}-{it.get('bidNtceOrd')}] {it.get('bidNtceNm')}")
    print(f"  {it.get('ntceInsttNm')} / 수요 {it.get('dminsttNm')} / 추정가격 {it.get('presmptPrce')} / {it.get('cntrctCnclsMthdNm')}")

    for i in range(1, 11):
        url = it.get(f"ntceSpecDocUrl{i}")
        if not url:
            continue
        given = it.get(f"ntceSpecFileNm{i}") or ""
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60, context=CTX) as r:
                data = r.read()
                name = safe_name(given or filename_from_headers(r.headers, f"spec{i}"))
        except urllib.error.URLError as e:
            print(f"  파일{i} 실패: {e}")
            continue
        path = out / "원본" / f"{i:02d}_{name}"
        path.write_bytes(data)
        print(f"  파일{i}: {path.name} ({len(data):,} bytes)")


if __name__ == "__main__":
    main()
