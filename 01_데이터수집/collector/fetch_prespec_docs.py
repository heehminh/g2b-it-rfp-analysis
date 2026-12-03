"""
사전규격(용역) 1건의 상세정보 + 규격문서 파일 다운로드

사용 예:
    python fetch_prespec_docs.py --no R26BD00309774 --keyword ERP --begin 20261127 --end 20261203 \
        --out "../../03_RFP수집/타기관/2026_포항테크노파크_ERP그룹웨어구축"

- 사전규격 검색 API(getPublicPrcureThngInfoServcPPSSrch)를 기간+키워드로 조회한 뒤 사전규격등록번호로 1건을 고릅니다.
- specDocFileUrl1~5 를 내려받아 <out>/원본/ 에 저장하고, 메타정보는 <out>/meta.json 에 저장합니다.
"""
import argparse
import json
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
API = "https://apis.data.go.kr/1230000/ao/HrcspSsstndrdInfoService/getPublicPrcureThngInfoServcPPSSrch"
UA = {"User-Agent": "Mozilla/5.0"}
CTX = ssl.create_default_context()


def load_key() -> str:
    for line in (HERE / ".env").read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("DATA_GO_KR_KEY="):
            return urllib.parse.unquote(line.split("=", 1)[1].strip().strip('"').strip("'"))
    sys.exit(".env 에 DATA_GO_KR_KEY 가 없습니다.")


def search(key, keyword, begin, end):
    items, page = [], 1
    while True:
        q = urllib.parse.urlencode({
            "serviceKey": key, "pageNo": page, "numOfRows": 100, "inqryDiv": 1, "type": "json",
            "inqryBgnDt": begin + "0000", "inqryEndDt": end + "2359", "prdctClsfcNoNm": keyword})
        d = json.loads(urllib.request.urlopen(urllib.request.Request(f"{API}?{q}", headers=UA), timeout=30, context=CTX).read())
        body = d["response"]["body"]
        got = body.get("items") or []
        if isinstance(got, dict):
            got = got.get("item", [])
        if isinstance(got, dict):
            got = [got]
        items += got
        if len(items) >= int(body.get("totalCount", 0)) or not got:
            return items
        page += 1


def filename_from_headers(headers, fallback):
    cd = headers.get("Content-Disposition", "") or ""
    m = re.search(r"filename\*=(?:UTF-8'')?([^;]+)", cd, re.I)
    if m:
        return urllib.parse.unquote(m.group(1).strip().strip('"'))
    m = re.search(r'filename="?([^";]+)"?', cd, re.I)
    if m:
        raw = m.group(1)
        for enc in ("utf-8", "cp949"):
            try:
                name = urllib.parse.unquote(raw.encode("latin-1").decode(enc))
                return name
            except (UnicodeDecodeError, UnicodeEncodeError):
                continue
        return urllib.parse.unquote(raw)
    return fallback


def safe_name(name):
    name = re.sub(r'[\\/:*?"<>|\r\n]+', "_", name).strip()
    return name[:150] or "file"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no", required=True, help="사전규격등록번호")
    ap.add_argument("--keyword", required=True)
    ap.add_argument("--begin", required=True, help="YYYYMMDD (조회기간 최대 7일)")
    ap.add_argument("--end", required=True, help="YYYYMMDD")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    out = (HERE / a.out).resolve() if not Path(a.out).is_absolute() else Path(a.out)
    (out / "원본").mkdir(parents=True, exist_ok=True)

    items = search(load_key(), a.keyword, a.begin, a.end)
    hit = [it for it in items if it.get("bfSpecRgstNo") == a.no]
    if not hit:
        sys.exit(f"{a.no} 를 찾지 못했습니다. (검색결과 {len(items)}건)")
    it = hit[0]
    (out / "meta.json").write_text(json.dumps(it, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[{it['bfSpecRgstNo']}] {it.get('prdctClsfcNoNm')}")
    print(f"  발주기관 {it.get('orderInsttNm')} / 실수요 {it.get('rlDminsttNm')} / 배정예산 {it.get('asignBdgtAmt')}")
    print(f"  접수 {it.get('rcptDt')} / 의견마감 {it.get('opninRgstClseDt')} / 납품일수 {it.get('dlvrDaynum')} / 입찰공고 {it.get('bidNtceNoList')}")

    for i in range(1, 6):
        url = it.get(f"specDocFileUrl{i}")
        if not url:
            continue
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60, context=CTX) as r:
                data = r.read()
                name = safe_name(filename_from_headers(r.headers, f"specDoc{i}"))
                ctype = r.headers.get("Content-Type")
        except urllib.error.URLError as e:
            print(f"  파일{i} 다운로드 실패: {e}")
            continue
        path = out / "원본" / f"{i:02d}_{name}"
        path.write_bytes(data)
        print(f"  파일{i}: {path.name}  ({len(data):,} bytes, {ctype})")


if __name__ == "__main__":
    main()
