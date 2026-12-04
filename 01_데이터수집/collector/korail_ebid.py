"""
한국철도공사 전자조달시스템(ebid.korail.com) 용역 입찰공고 상세 + 첨부파일 다운로드

한국철도공사 본사 용역 공고는 나라장터가 아니라 자체 전자조달시스템에 게시됩니다.
공고 상세 페이지(로그인 불필요)가 화면을 그릴 때 호출하는 조회 요청(/comnRfc.do,
ZMME_EBID_INFO_0010F)을 그대로 사용합니다.

※ 공식 OpenAPI가 아닌 웹 화면용 내부 요청이라 예고 없이 바뀔 수 있습니다.
   조회·다운로드만 하며, 요청 간격을 두고 소량만 사용하세요.

사용 예:
    python korail_ebid.py --no 9255692-00 --out "../../03_RFP수집/타기관/2026_한국철도공사_업무지원시스템통합구축"
    python korail_ebid.py --no 9255692-00 --list-only      # 첨부 목록만 확인
"""
import argparse
import json
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from fetch_prespec_docs import safe_name

BASE = "https://ebid.korail.com"
HERE = Path(__file__).resolve().parent
CTX = ssl.create_default_context()
UA = {"User-Agent": "Mozilla/5.0", "X-Requested-With": "XMLHttpRequest"}


def rfc(func: str, params: dict) -> dict:
    """comnRfc.do 호출 → {파라미터명: 값} 딕셔너리"""
    ptab = [{"value_string": v, "name": k} for k, v in params.items()]
    body = urllib.parse.urlencode({"p": json.dumps(ptab), "fn": json.dumps({"ZFUNCNM": func})}).encode()
    req = urllib.request.Request(f"{BASE}/comnRfc.do", data=body, headers=UA, method="POST")
    with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
        outer = json.loads(r.read().decode("utf-8"))
    inner = json.loads(outer["data"])
    return {x["name"]: x.get("value") for x in inner.get("itab", [])}


def detail(bidinv: str, stnum: str = "00") -> dict:
    """용역 입찰공고 상세"""
    return rfc("ZMME_EBID_INFO_0010F", {"I_ZBIDINV": bidinv, "I_ZESTNUMM": stnum, "I_LIFNR": ""})


def prespec_detail(doknr: str) -> dict:
    """사전공개(제안요청서·규격) 상세"""
    return rfc("ZMME_EBID_INFO_0005", {"I_DOKNR": doknr})


def prespec_opinions(doknr: str) -> dict:
    """사전공개에 등록된 의견 목록"""
    return rfc("ZMME_EBID_INFO_0006", {"I_GUBUN": "L", "I_DOKNR": doknr})


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--no", help="ebid 용역 입찰공고번호 (예: 9255692-00)")
    g.add_argument("--prespec", help="사전공개 문서번호 doknr (예: 1000027149)")
    ap.add_argument("--stnum", default="00", help="입찰공고 차수 (기본 00)")
    ap.add_argument("--out", help="저장 폴더")
    ap.add_argument("--list-only", action="store_true")
    a = ap.parse_args()

    if a.no:
        d = detail(a.no, a.stnum)
        meta = {"source": "ebid.korail.com", "kind": "입찰공고", "bidinv": a.no, "stnum": a.stnum, "detail": d}
    else:
        d = prespec_detail(a.prespec)
        meta = {"source": "ebid.korail.com", "kind": "사전공개", "doknr": a.prespec, "detail": d}
        try:
            meta["opinions"] = prespec_opinions(a.prespec)
        except Exception as e:  # 의견 조회 실패는 무시
            meta["opinions_error"] = str(e)
    if d.get("E_SUBRC") not in ("S", None):
        sys.exit(f"조회 실패: {d.get('E_SUBRC')} {d.get('E_MSG')}")
    docs = d.get("ET_DOCLIST") or []
    # 사전공개 다운로드 링크에는 등록일(erdat)이 붙음
    erdat = next((v[0].get("erdat", "") for v in d.values()
                  if isinstance(v, list) and v and isinstance(v[0], dict) and "erdat" in v[0]), "")
    print(f"[{a.no or a.prespec}] 첨부 {len(docs)}개")
    for x in docs:
        print(f"  {x.get('flidx')}: {x.get('filnm')}")
    if a.list_only or not a.out:
        return

    out = Path(a.out) if Path(a.out).is_absolute() else (HERE / a.out).resolve()
    (out / "원본").mkdir(parents=True, exist_ok=True)
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    for x in docs:
        url = f"{BASE}/file/fileDownload.do?doknr={x['doknr']}&fileidx={x['flidx']}"
        if a.prespec:
            url += f"&dokar={x.get('dokar', '')}&erdat={erdat}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60, context=CTX) as r:
                data = r.read()
        except urllib.error.URLError as e:
            print(f"  실패 {x.get('filnm')}: {e}")
            continue
        path = out / "원본" / f"{int(x['flidx']):02d}_{safe_name(x.get('filnm') or 'file')}"
        path.write_bytes(data)
        print(f"  저장: {path.name} ({len(data):,} bytes)")
        time.sleep(0.5)


if __name__ == "__main__":
    main()
