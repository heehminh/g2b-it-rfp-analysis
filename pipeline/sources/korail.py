"""
한국철도공사 전자조달시스템(ebid.korail.com)

한국철도공사 본사 용역 공고는 나라장터가 아니라 자체 전자조달시스템에 게시됩니다.
공고 상세 페이지(로그인 불필요)가 화면을 그릴 때 호출하는 조회 요청을 그대로 사용합니다.

※ 공식 OpenAPI가 아닌 웹 화면용 내부 요청이라 예고 없이 바뀔 수 있습니다.
   조회·다운로드만 하며, 요청 간격을 두고 소량만 사용하세요.
"""
import json
import time
import urllib.parse
from pathlib import Path

from .http import download, fetch

BASE = "https://ebid.korail.com"
XHR = {"X-Requested-With": "XMLHttpRequest"}
DELAY = 1.0


class EbidError(RuntimeError):
    pass


def rfc(func: str, params: dict) -> dict:
    """조회 요청 → {파라미터명: 값}"""
    ptab = [{"value_string": v, "name": k} for k, v in params.items()]
    body = urllib.parse.urlencode({"p": json.dumps(ptab), "fn": json.dumps({"ZFUNCNM": func})}).encode()
    data, _ = fetch(f"{BASE}/comnRfc.do", data=body, headers=XHR)
    inner = json.loads(json.loads(data.decode("utf-8"))["data"])
    return {x["name"]: x.get("value") for x in inner.get("itab", [])}


def bid_detail(bidinv: str, stnum: str = "00") -> dict:
    """용역 입찰공고 상세"""
    return rfc("ZMME_EBID_INFO_0010F", {"I_ZBIDINV": bidinv, "I_ZESTNUMM": stnum, "I_LIFNR": ""})


def rfp_list(begin: str, end: str) -> list[dict]:
    """사전공개 > 제안요청서 목록 (접수일자 YYYYMMDD~YYYYMMDD, 화면 기준 최대 90일)"""
    d = rfc("ZMME_EBID_INFO_0004", {"I_POART": "3", "I_DOKNR": "", "I_PERNM": "", "I_PRDNM": "",
                                     "I_DAT_FR": begin, "I_DAT_TO": end})
    check(d)
    return d.get("ET_ZSMMM1007") or []


# 담당자 이름·전화 등 개인정보 필드: 저장하기 전에 뺀다
PERSONAL_KEYS = {"pernm", "pernm2", "prtel", "prtel2", "persno", "persno2",
                 "zzname", "zzemail", "zztelno", "zzpernr", "zzpernr_t"}


def sanitize(obj):
    """응답에서 개인정보 필드를 뺀 사본"""
    if isinstance(obj, dict):
        return {k: sanitize(v) for k, v in obj.items() if k.lower() not in PERSONAL_KEYS}
    if isinstance(obj, list):
        return [sanitize(x) for x in obj]
    return obj


def prespec_detail(doknr: str) -> dict:
    """사전공개(제안요청서·규격) 상세"""
    return rfc("ZMME_EBID_INFO_0005", {"I_DOKNR": doknr})


def prespec_opinions(doknr: str) -> dict:
    """사전공개에 등록된 의견 목록"""
    return rfc("ZMME_EBID_INFO_0006", {"I_GUBUN": "L", "I_DOKNR": doknr})


def check(d: dict) -> None:
    if d.get("E_SUBRC") not in ("S", None):
        raise EbidError(f"조회 실패: {d.get('E_SUBRC')} {d.get('E_MSG')}")


def doc_list(d: dict) -> list[dict]:
    return d.get("ET_DOCLIST") or []


def download_docs(d: dict, dest_dir: Path, prespec: bool = False, log=print) -> list[Path]:
    """상세 응답의 첨부를 dest_dir 에 저장"""
    # 사전공개 다운로드 링크에는 등록일(erdat)이 붙음
    erdat = next((v[0].get("erdat", "") for v in d.values()
                  if isinstance(v, list) and v and isinstance(v[0], dict) and "erdat" in v[0]), "")
    saved = []
    for x in doc_list(d):
        url = f"{BASE}/file/fileDownload.do?doknr={x['doknr']}&fileidx={x['flidx']}"
        if prespec:
            url += f"&dokar={x.get('dokar', '')}&erdat={erdat}"
        try:
            path = download(url, dest_dir, int(x["flidx"]), x.get("filnm") or "file")
        except OSError as e:
            log(f"  실패 {x.get('filnm')}: {e}")
            continue
        saved.append(path)
        log(f"  저장: {path.name} ({path.stat().st_size:,} bytes)")
        time.sleep(DELAY)
    return saved
