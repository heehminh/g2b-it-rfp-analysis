"""IT 뉴스 RSS: 업계에서 요즘 나오는 말을 뽑기 위한 기사 제목·요약"""
import html
import re
import xml.etree.ElementTree as ET
from datetime import date
from email.utils import parsedate_to_datetime

from .http import fetch

FEEDS = {
    "전자신문 SW": "https://rss.etnews.com/04043.xml",
    "전자신문 AI": "https://rss.etnews.com/04046.xml",
    "전자신문 보안": "https://rss.etnews.com/04045.xml",
    "ZDNet Korea": "https://feeds.feedburner.com/zdkorea",
    "ITWorld": "https://www.itworld.co.kr/feed",
}


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def parse_rss(data: bytes) -> list[dict]:
    """RSS 2.0 → [{title, desc, day}]"""
    out = []
    for it in ET.fromstring(data).iter("item"):
        try:
            day = parsedate_to_datetime(it.findtext("pubDate") or "").date()
        except (TypeError, ValueError):
            day = None
        out.append({"title": _clean(it.findtext("title")), "desc": _clean(it.findtext("description")), "day": day,
                    "link": (it.findtext("link") or "").strip()})
    return out


def _title_key(title: str) -> str:
    return re.sub(r"\s+", "", title).lower()


def fetch_all(feeds=None, log=None) -> list[dict]:
    """모든 피드의 기사. 한 피드가 실패해도 나머지는 계속 (log(이름, 오류) 로 알림).
    같은 기사가 여러 피드에 실리므로(전자신문 SW·AI·보안 등) 링크나 제목이 같으면 한 번만 넣는다.
    그러지 않으면 기사 1건이 피드 3곳에 실린 것만으로 '기사 3건 이상' 기준을 넘는다"""
    items, seen = [], set()
    for name, url in (feeds or FEEDS).items():
        try:
            data, _ = fetch(url, timeout=30)
            got = parse_rss(data)
        except Exception as e:  # 네트워크·XML 오류 모두 그 피드만 건너뜀
            if log:
                log(name, e)
            continue
        for it in got:
            keys = {("t", _title_key(it["title"]))} if it["title"] else set()
            if it["link"]:
                keys.add(("l", it["link"]))
            if keys & seen:
                continue
            seen |= keys
            items.append(it)
    return items
