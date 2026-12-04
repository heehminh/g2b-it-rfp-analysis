"""
조달청 나라장터 OpenAPI (공공데이터포털)

- 입찰공고(용역): BidPublicInfoService02 / getBidPblancListInfoServcPPSSrch02
  조회기간 1회 최대 7일 (2026-11-10 변경, 초과 시 resultCode 07)
- 사전규격(용역): HrcspSsstndrdInfoService / getPublicPrcureThngInfoServcPPSSrch
  장기간 조회 가능
- 정보화사업여부(infoBizYn), SW사업대상여부(swBizObjYn)는 누락이 많아 키워드 검색을 기본으로 함
"""
import json
import time
import urllib.parse
from datetime import date, timedelta

from django.conf import settings

from .http import fetch

BID_URL = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService02/getBidPblancListInfoServcPPSSrch02"
PRESPEC_URL = "https://apis.data.go.kr/1230000/ao/HrcspSsstndrdInfoService/getPublicPrcureThngInfoServcPPSSrch"
BID_MAX_DAYS = 7

# CSV로 보여줄 주요 필드 (필드명: 한글명)
BID_COLS = {
    "bidNtceNo": "입찰공고번호", "bidNtceOrd": "차수", "bidNtceDt": "공고일시", "bidNtceNm": "공고명",
    "ntceInsttNm": "공고기관", "dminsttNm": "수요기관", "infoBizYn": "정보화사업여부",
    "pubPrcrmntLrgClsfcNm": "공공조달대분류", "presmptPrce": "추정가격", "asignBdgtAmt": "배정예산",
    "cntrctCnclsMthdNm": "계약방법", "techAbltEvlRt": "기술평가비율", "bidPrceEvlRt": "가격평가비율",
    "bfSpecRgstNo": "사전규격번호", "ntceSpecFileNm1": "규격서파일명1", "bidNtceDtlUrl": "상세URL",
}
PRESPEC_COLS = {
    "bfSpecRgstNo": "사전규격번호", "rcptDt": "접수일시", "prdctClsfcNoNm": "사업명",
    "orderInsttNm": "발주기관", "rlDminsttNm": "실수요기관", "swBizObjYn": "SW사업여부",
    "asignBdgtAmt": "배정예산", "opninRgstClseDt": "의견마감", "bidNtceNoList": "입찰공고번호",
    "specDocFileUrl1": "규격문서URL1",
}


class ApiError(RuntimeError):
    pass


def service_key() -> str:
    if not settings.DATA_GO_KR_KEY:
        raise ApiError(".env 에 DATA_GO_KR_KEY 가 없습니다.")
    return settings.DATA_GO_KR_KEY


def call(url: str, params: dict, rows: int = 100) -> list[dict]:
    """모든 페이지를 받아 item 목록으로 반환"""
    key = service_key()
    items, page = [], 1
    while True:
        q = urllib.parse.urlencode({"serviceKey": key, "pageNo": page, "numOfRows": rows, "type": "json", **params})
        body, _ = fetch(f"{url}?{q}", timeout=30)
        text = body.decode("utf-8", "replace")
        try:
            d = json.loads(text)
        except json.JSONDecodeError:
            raise ApiError(f"JSON이 아닌 응답(대개 인증·파라미터 오류): {text[:300]}")
        if "response" not in d:  # 게이트웨이 오류 (키 미등록 등)
            raise ApiError(text[:300])
        h = d["response"].get("header", {})
        if h.get("resultCode") not in ("00", None):
            raise ApiError(f"{h.get('resultCode')} {h.get('resultMsg')}")
        b = d["response"]["body"]
        got = b.get("items") or []
        if isinstance(got, dict):  # 결과가 1건이면 dict로 오는 경우 대비
            got = got.get("item", [])
        if isinstance(got, dict):
            got = [got]
        items += got
        if len(items) >= int(b.get("totalCount", 0)) or not got:
            return items
        page += 1


def windows(begin: date, end: date, days: int):
    s = begin
    while s <= end:
        e = min(s + timedelta(days=days - 1), end)
        yield s, e
        s = e + timedelta(days=1)


def _range(s: date, e: date) -> dict:
    return {"inqryDiv": 1, "inqryBgnDt": s.strftime("%Y%m%d") + "0000", "inqryEndDt": e.strftime("%Y%m%d") + "2359"}


def search_bids(begin: date, end: date, name: str = "", ntce_instt: str = "", dminstt: str = "",
                sleep: float = 0.1, on_window=None) -> list[dict]:
    """입찰공고(용역) 검색. 7일 단위로 나눠 호출하고 (공고번호, 차수)로 중복 제거"""
    p = {k: v for k, v in {"bidNtceNm": name, "ntceInsttNm": ntce_instt, "dminsttNm": dminstt}.items() if v}
    rows, seen = [], set()
    for s, e in windows(begin, end, BID_MAX_DAYS):
        got = call(BID_URL, {**_range(s, e), **p})
        for r in got:
            k = (r.get("bidNtceNo"), r.get("bidNtceOrd"))
            if k not in seen:
                seen.add(k)
                rows.append(r)
        if on_window:
            on_window(s, e, len(got))
        time.sleep(sleep)
    rows.sort(key=lambda r: r.get("bidNtceDt", ""), reverse=True)
    return rows


def search_prespecs(begin: date, end: date, name: str = "", ntce_instt: str = "", dminstt: str = "",
                    days: int = 90, sleep: float = 0.1, on_window=None) -> list[dict]:
    """사전규격(용역) 검색. days 단위로 나눠 호출하고 사전규격번호로 중복 제거"""
    p = {k: v for k, v in {"prdctClsfcNoNm": name, "ntceInsttNm": ntce_instt, "dminsttNm": dminstt}.items() if v}
    rows, seen = [], set()
    for s, e in windows(begin, end, days):
        got = call(PRESPEC_URL, {**_range(s, e), **p})
        for r in got:
            if r.get("bfSpecRgstNo") not in seen:
                seen.add(r.get("bfSpecRgstNo"))
                rows.append(r)
        if on_window:
            on_window(s, e, len(got))
        time.sleep(sleep)
    rows.sort(key=lambda r: r.get("rcptDt", ""), reverse=True)
    return rows


def bid_doc_links(item: dict) -> list[tuple[int, str, str]]:
    """입찰공고 공고규격서 (번호, URL, 파일명) 최대 10개"""
    return [(i, item[f"ntceSpecDocUrl{i}"], item.get(f"ntceSpecFileNm{i}") or "")
            for i in range(1, 11) if item.get(f"ntceSpecDocUrl{i}")]


def prespec_doc_links(item: dict) -> list[tuple[int, str, str]]:
    """사전규격 규격문서 (번호, URL, 파일명) 최대 5개. 파일명은 응답 헤더에서"""
    return [(i, item[f"specDocFileUrl{i}"], "") for i in range(1, 6) if item.get(f"specDocFileUrl{i}")]
