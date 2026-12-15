"""ITFIND(정보통신기획평가원 IT 지식포털) RSS: ICT 유관기관 보고서 (저장은 pipeline.orgreports, 모델 OrgReport)

- 공공데이터포털 '한국연구재단_ICT동향정보' 오픈 API(open.itfind.or.kr/openapi)는 2026-12-15 에 서비스 16개 모두
  resultCode 99 'connect timed out'(키와 상관없이, 제공기관 서버 쪽 고장)이라 같은 자료를 RSS 로 받는다.
- 피드마다 최근 50건쯤만 준다(유관기관 동향은 약 1주 분량) → 뉴스 피드처럼 자주 받아 쌓아야 빠지는 게 없다.
- http:// 주소는 연결을 끊어 https:// 를 쓴다 (인증서 검사 통과).
- 항목: 제목·요약(description)·발행일·발행 기관(dc:creator)·링크(getFile 다운로드)·guid(외부 원문 또는 ITFIND 뷰어).
"""
import re
import urllib.parse
import xml.etree.ElementTree as ET

from .http import fetch
from .news import _clean, parse_day

URL = "https://www.itfind.or.kr/ccenter/rss.do?codeAlias={alias}&rssType=02"   # 02 = RSS 2.0
# 앞에 둔 피드의 종류가 먼저 붙는다 ('all' 은 다른 피드와 겹치므로 마지막: 다른 피드에 없는 것만 남음)
FEEDS = {"periodical": "IITP 간행물", "trend": "유관기관 동향", "analysis": "분석 리포트", "all": "ITFIND 전체"}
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
