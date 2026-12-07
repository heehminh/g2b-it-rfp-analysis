"""
조달청 나라장터 OpenAPI (공공데이터포털)

- 입찰공고(용역): BidPublicInfoService02 / getBidPblancListInfoServcPPSSrch02
  조회기간 1회 최대 7일 (2026-11-10 변경, 초과 시 resultCode 07)
- 사전규격(용역): HrcspSsstndrdInfoService / getPublicPrcureThngInfoServcPPSSrch
  장기간 조회 가능
- 한 페이지 최대 999건으로 받음 (용역 입찰공고 1주일 약 5천 건 → 6번 호출)
- 정보화사업 고르기: 입찰공고는 공공조달분류(ICT 서비스), 사전규격은 SW사업여부·세부품명 코드(8111…)에
  사업명 키워드를 더함 (정보화사업여부 infoBizYn 은 누락이 많음)
- 담당자 이름·전화·이메일 등 개인정보는 저장하지 않음: 원본 응답은 KEEP_* 목록의 키만 남김
"""
import json
import re
import time
import urllib.parse
from datetime import date, timedelta

from django.conf import settings

from .http import fetch

BID_URL = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService02/getBidPblancListInfoServcPPSSrch02"
PRESPEC_URL = "https://apis.data.go.kr/1230000/ao/HrcspSsstndrdInfoService/getPublicPrcureThngInfoServcPPSSrch"
BID_MAX_DAYS = 7
PAGE_ROWS = 999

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

# ---------------------------------------------------------------- 저장할 원본 키 (개인정보 제외)

KEEP_BID = (
    ["bidNtceNo", "bidNtceOrd", "bidNtceNm", "ntceKindNm", "reNtceYn", "rgstTyNm", "bidNtceDt", "rgstDt", "chgDt",
     "chgNtceRsn", "ntceInsttCd", "ntceInsttNm", "dminsttCd", "dminsttNm", "infoBizYn", "srvceDivNm",
     "pubPrcrmntLrgClsfcNm", "pubPrcrmntMidClsfcNm", "pubPrcrmntClsfcNm", "pubPrcrmntClsfcNo",
     "presmptPrce", "asignBdgtAmt", "VAT", "cntrctCnclsMthdNm", "bidMethdNm", "sucsfbidMthdNm",
     "techAbltEvlRt", "bidPrceEvlRt", "bfSpecRgstNo", "orderPlanUntyNo", "untyNtceNo", "refNo",
     "bidBeginDt", "bidClseDt", "opengDt", "bidNtceDtlUrl", "bidNtceUrl", "stdNtceDocUrl"]
    + [f"ntceSpecDocUrl{i}" for i in range(1, 11)] + [f"ntceSpecFileNm{i}" for i in range(1, 11)])
KEEP_PRESPEC = (
    ["bfSpecRgstNo", "prdctClsfcNoNm", "orderInsttNm", "rlDminsttNm", "rcptDt", "rgstDt", "chgDt",
     "asignBdgtAmt", "swBizObjYn", "bsnsDivNm", "bidNtceNoList", "opninRgstClseDt", "dlvrTmlmtDt",
     "dlvrDaynum", "prdctDtlList", "refNo"]
    + [f"specDocFileUrl{i}" for i in range(1, 6)])


def sanitize(item: dict, kind: str) -> dict:
    """원본 응답에서 저장할 키만 남김 (담당자·집행관 등 개인정보와 앞으로 추가될 필드는 버림)"""
    keep = KEEP_BID if kind == "bid" else KEEP_PRESPEC
    return {k: item[k] for k in keep if item.get(k) not in (None, "")}


# ---------------------------------------------------------------- 정보화사업 고르기

ICT_LARGE = {"ICT 서비스"}
# 사전규격 세부품명: 8111… = 컴퓨터·정보시스템 서비스. 그 밖의 정보화 세부품명
ICT_ITEM_CODE = re.compile(r"\^8111\d+\^")
ICT_ITEM_NAMES = re.compile(
    r"\^(?:정보화전략계획서비스|정보시스템감리서비스|IT운영유지관리전문가제공서비스|데이터서비스|"
    r"공간정보DB구축서비스|디지털콘텐츠개발서비스|정보시스템개발서비스|정보시스템유지관리서비스)\]")
# 사업명 키워드 (분류 코드가 빠진 공고 보완)
INCLUDE = re.compile(
    r"정보시스템|정보화|전산|소프트웨어|(?<![A-Za-z])SW(?![A-Za-z])|ERP|그룹웨어|전자\s*결재|포털|홈페이지|"
    r"플랫폼|데이터베이스|(?<![A-Za-z])DB(?![A-Za-z])|ISP|ISMP|클라우드|(?<![A-Za-z])AI(?![A-Za-z])|인공지능|"
    r"빅데이터|챗봇|RPA|모바일\s*앱|정보보안|보안관제|개인정보", re.I)
EXCLUDE = re.compile(r"청소|경비|폐기물|급식|조리|운송|여행|숙박|조경|방역|소독|차량\s*임차|건축|토목|설계용역", re.I)


def _s(v) -> str:
    return str(v or "").strip()


def is_ict_bid(it: dict) -> bool:
    if _s(it.get("pubPrcrmntLrgClsfcNm")) in ICT_LARGE or _s(it.get("infoBizYn")) == "Y":
        return True
    name = _s(it.get("bidNtceNm"))
    return bool(INCLUDE.search(name)) and not EXCLUDE.search(name)


def is_ict_prespec(it: dict) -> bool:
    if _s(it.get("swBizObjYn")) == "Y":
        return True
    dtl = _s(it.get("prdctDtlList"))
    if ICT_ITEM_CODE.search(dtl) or ICT_ITEM_NAMES.search(dtl):
        return True
    name = _s(it.get("prdctClsfcNoNm"))
    return bool(INCLUDE.search(name)) and not EXCLUDE.search(name)


# 첨부를 받을 중점 분야 (ERP·경영지원·업무포털·정보계, 정보시스템 구축·컨설팅). 분야 분류 규칙(2단계)이 생기면 그쪽으로 옮김
# "정보시스템"은 흔한 말이라 구축·컨설팅 말이 함께 있고 유지보수·운영 성격이 아닐 때만
_IS_BUILD = (r"^(?!.*(?:유지\s*(?:보수|관리)|임차|라이[선센]스|점검|위탁\s*운영|운영\s*(?:지원|관리|용역|위탁)))"
             r"(?!.*(?:(?:버스|도시|공간|지리|교통|주차)\s*정보|GIS))"  # 현장·지리 정보 계열은 제외
             r"(?=.*(?:구축|고도화|개발|전환|ISP|ISMP|BPR|PMO)).*?정보\s*시스템")
FOCUS = re.compile(
    r"ERP|전사적\s*자원|경영\s*(?:지원|정보|관리)\s*시스템|경영정보|인사|급여|회계|재무|예산|그룹웨어|"
    r"전자\s*결재|업무\s*포털|내부\s*포털|사내\s*포털|그룹\s*포털|임직원\s*포털|직원\s*포털|통합\s*포털|인트라넷|업무\s*지원|행정\s*정보\s*시스템|통합\s*업무|"
    r"업무\s*관리\s*시스템|EIP|정보계|" + _IS_BUILD, re.I)
FOCUS_EXCLUDE = re.compile(r"통신망|네트워크|전산망|감리|스토리지|데이터\s*구매", re.I)


def is_focus(title: str) -> bool:
    return bool(FOCUS.search(title or "")) and not FOCUS_EXCLUDE.search(title or "")


# 제안요청서로 쓸 만한 첨부 파일명
RFP_FILE = re.compile(r"제안\s*요청|과업\s*(?:지시|내용|이행\s*요청|설명)|시방서|규격서|요구\s*사항", re.I)
NOT_RFP_FILE = re.compile(r"공고문|공고서|서약|산출\s*내역|협약|유의서|서식|양식|\.zip$", re.I)


def is_rfp_file(name: str) -> bool:
    return bool(RFP_FILE.search(name or "")) and not NOT_RFP_FILE.search(name or "")


# ---------------------------------------------------------------- 호출

class ApiError(RuntimeError):
    pass


calls_made = 0  # 이번 실행에서 부른 횟수 (하루 호출 한도 관리)


def service_key() -> str:
    if not settings.DATA_GO_KR_KEY:
        raise ApiError(".env 에 DATA_GO_KR_KEY 가 없습니다.")
    return settings.DATA_GO_KR_KEY


def call(url: str, params: dict, rows: int = PAGE_ROWS) -> list[dict]:
    """모든 페이지를 받아 item 목록으로 반환. 한 페이지라도 실패하면 ApiError"""
    global calls_made
    key = service_key()
    items, page = [], 1
    while True:
        q = urllib.parse.urlencode({"serviceKey": key, "pageNo": page, "numOfRows": rows, "type": "json", **params})
        calls_made += 1
        body, _ = fetch(f"{url}?{q}", timeout=60)
        text = body.decode("utf-8", "replace")
        try:
            d = json.loads(text)
        except json.JSONDecodeError:
            raise ApiError(f"JSON이 아닌 응답(인증 오류·하루 호출 한도 초과 등): {text[:300]}")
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


def list_bids(s: date, e: date) -> list[dict]:
    """입찰공고(용역) 한 구간 전체 (최대 7일)"""
    return call(BID_URL, _range(s, e))


def list_prespecs(s: date, e: date) -> list[dict]:
    """사전규격(용역) 한 구간 전체"""
    return call(PRESPEC_URL, _range(s, e))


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
