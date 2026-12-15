"""ITFIND(정보통신기획평가원 IT 지식포털) RSS: ICT 유관기관 보고서 (저장은 pipeline.orgreports, 모델 OrgReport)

- 공공데이터포털 '한국연구재단_ICT동향정보' 오픈 API(open.itfind.or.kr/openapi)는 2026-12-15 에 서비스 16개 모두
  resultCode 99 'connect timed out'(키와 상관없이, 제공기관 서버 쪽 고장)이라 같은 자료를 RSS 로 받는다.
- 피드마다 최근 50건쯤만 준다(유관기관 동향은 약 1주 분량) → 뉴스 피드처럼 자주 받아 쌓아야 빠지는 게 없다.
- http:// 주소는 연결을 끊어 https:// 를 쓴다 (인증서 검사 통과).
- 항목: 제목·요약(description)·발행일·발행 기관(dc:creator)·링크(getFile 다운로드)·guid(외부 원문 또는 ITFIND 뷰어).
- 지난 자료는 웹 목록(LISTS)을 기간으로 걸러 페이지마다 읽고, 요약은 상세 화면에서 가져온다 (list_page, detail).
  번호 앞자리: 02-001 = 정기간행물(유관기관 간행물·IITP 간행물), 02-004 = 기술·산업 동향(분석 리포트 포함).
"""
import html as _html
import re
import urllib.parse
import xml.etree.ElementTree as ET

from .http import fetch
from .news import _clean, parse_day

URL = "https://www.itfind.or.kr/ccenter/rss.do?codeAlias={alias}&rssType=02"   # 02 = RSS 2.0
# 앞에 둔 피드의 종류가 먼저 붙는다 ('all' 은 다른 피드와 겹치므로 마지막: 다른 피드에 없는 것만 남음)
FEEDS = {"periodical": "정기간행물", "trend": "기술·산업 동향", "analysis": "분석 리포트", "all": "ITFIND 전체"}
DC = "{http://purl.org/dc/elements/1.1/}"
_ZW = re.compile(r"[​-‍﻿]")


def _text(s: str) -> str:
    return _clean(_ZW.sub("", s or ""))


def identifier(link: str) -> str:
    """링크의 identifier= 값 (없으면 링크 전체)"""
    q = urllib.parse.parse_qs(urllib.parse.urlparse(link or "").query)
    return (q.get("identifier") or q.get("id") or [link or ""])[0].strip()


def parse(data: bytes, kind: str) -> list[dict]:
    """RSS 2.0 → [{identifier, title, desc, publisher, kind, link, day}] (날짜·제목 없는 항목은 뺌)"""
    out = []
    for it in ET.fromstring(data).iter("item"):
        link = (it.findtext("link") or "").strip()
        guid = (it.findtext("guid") or "").strip()
        ident = identifier(link) or identifier(guid)
        title, day = _text(it.findtext("title")), parse_day(it.findtext("pubDate") or it.findtext(DC + "date"))
        if not ident or not title or not day:
            continue
        out.append({"identifier": ident[:40], "title": title, "desc": _text(it.findtext("description")),
                    "publisher": _text(it.findtext(DC + "creator")), "kind": kind,
                    "link": guid if guid.startswith("http") else link, "day": day})
    return out


def fetch_all(feeds=None, log=None) -> list[dict]:
    """모든 피드의 보고서 (같은 번호는 한 번, 앞 피드의 종류). 한 피드가 실패해도 나머지는 계속"""
    items, seen = [], set()
    for kind in (feeds or FEEDS):
        try:
            data, _ = fetch(URL.format(alias=kind), timeout=30)
            got = parse(data, kind)
        except Exception as e:  # 네트워크·XML 오류는 그 피드만 건너뜀
            if log:
                log(f"ITFIND {FEEDS.get(kind, kind)}", e)
            continue
        for it in got:
            if it["identifier"] not in seen:
                seen.add(it["identifier"])
                items.append(it)
    return items


# ---------------------------------------------------------------- 웹 목록 (지난 자료 채우기)

BASE = "https://www.itfind.or.kr/"
# 목록 주소 → 종류. 분야별 정책(policy/sector.do)은 과기정통부 보도자료 링크라(뉴스로 이미 모음), IITP Tech Now 는 영상이라 뺌
LISTS = {
    "trend/relatedOrgan.do": "periodical",          # 유관기관 간행물 (2025-01 부터 약 2,500건)
    "trend/ictBrief.do": "periodical",              # AI·ICT Brief
    "trend/iitp/ictSpotIssue.do": "periodical",     # ICT SPOT ISSUE
    "trend/iitp/ictTop10Issue.do": "periodical",    # ICT 10대 이슈
    "trend/iitp/digitalOutlook.do": "periodical",   # IITP Digital Outlook
    "trend/iitp/usProtectBrief.do": "periodical",   # IITP 디지털 통상 브리프
    "technology/sector.do": "trend",                # 분야별 기술·산업 (2025-01 부터 약 9,900건)
}
PAGE_ROWS = 50
DESC_MAX = 3000
_ROW = re.compile(r"<tr>(.*?)</tr>", re.S)
_LINK = re.compile(r'href="(/[^"]*Detail\.do\?id=([^"&]+))"[^>]*>(.*?)</a>', re.S)
_CELL = re.compile(r'data-cell-header="([^"]+)"[^>]*>(.*?)</t[dh]>', re.S)
_LAST = re.compile(r"goToPage\((\d+)\)")


def _plain(s: str) -> str:
    return _text(_html.unescape(re.sub(r"<[^>]+>", " ", s or "")))


def _get(path: str, **q) -> str:
    url = BASE + path + (("&" if "?" in path else "?") + urllib.parse.urlencode(q) if q else "")
    data, _ = fetch(url, timeout=60, retries=2)
    return data.decode("utf-8", "replace")


def parse_list(page: str, kind: str) -> tuple[list[dict], int]:
    """목록 화면 → ([{identifier, title, publisher, day, kind, detail}], 마지막 페이지 번호)"""
    out = []
    for tr in _ROW.findall(page):
        m = _LINK.search(tr)
        if not m:
            continue
        cells = {k: _plain(v) for k, v in _CELL.findall(tr)}
        day = parse_day(cells.get("발행일", ""))
        title = _plain(m.group(3))
        if not day or not title:
            continue
        out.append({"identifier": m.group(2).strip()[:40], "title": title, "publisher": cells.get("출처", ""),
                    "day": day, "kind": kind, "detail": m.group(1)})
    last = max([int(n) for n in _LAST.findall(page)] + [1])
    return out, last


def list_page(path: str, since, until, page: int = 1) -> tuple[list[dict], int]:
    """웹 목록 한 페이지 (발행일 since~until, 50건씩, 최근 것부터)"""
    h = _get(path, recordCountPerPage=PAGE_ROWS, pageNo=page,
             rangeBeginDate=since.isoformat(), rangeEndDate=until.isoformat())
    return parse_list(h, LISTS.get(path, "trend"))


def parse_detail(page: str) -> dict:
    """상세 화면 → {desc: 요약(목차 + 본문 앞부분), link: ITFIND 원문 뷰어}"""
    parts = re.findall(r'<div class="view_cont[^"]*">(.*?)</div>', page, re.S)
    desc = " ".join(p for p in (_plain(x) for x in parts) if p)
    m = re.search(r'<dl class="filedown">.*?href="([^"]+)"', page, re.S)
    link = m.group(1) if m and not m.group(1).endswith("identifier=") else ""
    return {"desc": desc if len(desc) <= DESC_MAX else desc[:DESC_MAX].rstrip() + "…", "link": link}


def detail(path: str) -> dict:
    return parse_detail(_get(path.lstrip("/")))
