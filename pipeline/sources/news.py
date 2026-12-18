"""IT 뉴스: RSS 피드 + Google 뉴스 검색 RSS 에서 기사 제목·요약을 받는다 (저장은 pipeline.articles).

- FEEDS: IT 전문 매체·정책 보도자료 피드만 넣는다. 종합 뉴스(속보·산업 전체)는 정치·경제 말이 섞여 용어가 흐려지므로 넣지 않음.
  2026-12-15 에 확인: 디지털데일리·보안뉴스는 RSS 주소가 HTML 을 돌려주고, 매일경제·바이라인·플래텀은 403 이라 뺐다.
- 피드는 최근 기사(보통 20~100건, 어떤 곳은 그날 것만)만 주므로 자주 받아 쌓아야 빠지는 기사가 없다.
- Google 뉴스 검색은 검색어 하나에 최대 100건, after:/before: 로 기간을 정할 수 있어 지난 기사를 채우는 데 쓴다.
"""
import html
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from .http import fetch

KST = timezone(timedelta(hours=9))

FEEDS = {
    "전자신문 SW": "https://rss.etnews.com/04043.xml",
    "전자신문 AI": "https://rss.etnews.com/04046.xml",
    "전자신문 보안": "https://rss.etnews.com/04045.xml",
    "전자신문 IT": "https://rss.etnews.com/02.xml",
    "전자신문 통신": "https://rss.etnews.com/03.xml",
    "전자신문 SW·IT": "https://rss.etnews.com/04.xml",
    "전자신문 전체": "https://rss.etnews.com/Section901.xml",
    "전자신문 속보": "https://rss.etnews.com/Section902.xml",
    "ZDNet Korea": "https://feeds.feedburner.com/zdkorea",
    "ITWorld": "https://www.itworld.co.kr/feed",
    "CIO Korea": "https://www.ciokorea.com/feed",
    "아이뉴스24 IT": "https://www.inews24.com/rss/news_it.xml",
    "블로터": "https://www.bloter.net/rss/allArticle.xml",
    "AI타임스": "https://www.aitimes.com/rss/allArticle.xml",
    "인공지능신문": "https://www.aitimes.kr/rss/allArticle.xml",
    "데일리시큐": "https://www.dailysecu.com/rss/allArticle.xml",
    "IT조선": "https://it.chosun.com/rss/allArticle.xml",
    "디지털투데이": "https://www.digitaltoday.co.kr/rss/allArticle.xml",
    "데이터넷": "https://www.datanet.co.kr/rss/allArticle.xml",
    "컴퓨터월드": "https://www.comworld.co.kr/rss/allArticle.xml",
    "IT비즈뉴스": "https://www.itbiznews.com/rss/allArticle.xml",
    "한국경제 IT": "https://www.hankyung.com/feed/it",
    "과기정통부 보도자료": "https://www.msit.go.kr/user/rss/rss.do?bbsSeqNo=94",
    # 2026-12-18 더함 (T-7). 정책브리핑(korea.kr) RSS 는 404 라 부처 누리집 RSS 를 바로 받음. 개인정보위·NIA 는 RSS 없음
    "행정안전부 보도자료": "https://www.mois.go.kr/gpms/view/jsp/rss/rss.jsp?ctxCd=1012",
    "조달청 보도자료": "https://www.pps.go.kr/kor/rssFeed.do?boardId=00060",
    "한국인터넷진흥원 보도자료": "https://kisa.or.kr/rss/402",
    "아이티데일리": "https://www.itdaily.kr/rss/allArticle.xml",
    "정보통신신문": "https://www.koit.co.kr/rss/allArticle.xml",
    "테크M": "https://www.techm.kr/rss/allArticle.xml",
}

# 부처 보도자료 중 IT 와 상관없는 것(산불·가뭄·입찰동향 …)이 대부분인 곳은 제목에 IT·디지털 말이 있는 것만 받음 (용어가 흐려지지 않게).
# 영어판 보도자료(조달청)도 뺌
IT_TITLE = re.compile(r"정보화|디지털|전자정부|AI|인공지능|데이터|클라우드|소프트웨어|SW|시스템|플랫폼|정보보호|개인정보|보안|사이버|해킹|"
                      r"네트워크|온라인|모바일|앱|누리집|홈페이지|전산|정보통신|ICT|IT|블록체인|메타버스|챗봇|지능형|스마트|"
                      r"전자조달|나라장터|혁신제품|공공서비스|API|양자|반도체")
IT_ONLY = {"행정안전부 보도자료", "조달청 보도자료"}


def it_title(title: str) -> bool:
    return bool(re.search(r"[가-힣]", title or "") and IT_TITLE.search(title or ""))

GOOGLE = "Google 뉴스"
GOOGLE_URL = "https://news.google.com/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko"


def _clean(s: str) -> str:
    # 행안부 보도자료 요약에는 한글 편집기 내용이 HTML 주석(<!--[data-hwpjson]{…}-->)으로 수만 자 들어 있음 → 주석부터 뺌
    s = re.sub(r"<!--.*?-->", " ", s or "", flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def parse_day(s: str) -> date | None:
    """RSS 날짜 → 한국 날짜. RFC 822('Mon, 07 Dec 2026 09:00:00 +0900', GMT 포함)와
    '2026-12-15 14:05:23'(한국 언론 CMS, 시간대 없음 = 한국 시간) 둘 다 읽는다"""
    s = (s or "").strip()
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
        return (d.astimezone(KST) if d.tzinfo else d).date()
    except (TypeError, ValueError, IndexError):
        pass
    m = re.search(r"(\d{1,2})\s+(\d{1,2})월\s+(\d{4})", s)   # 행안부: '금, 18 12월 2026 12:00:00 KST'
    if m:
        try:
            return date(int(m[3]), int(m[2]), int(m[1]))
        except ValueError:
            return None
    m = re.match(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", s)
    if m:
        try:
            return date(*map(int, m.groups()))
        except ValueError:
            return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return (d.astimezone(KST) if d.tzinfo else d).date()
    except ValueError:
        return None


def parse_rss(data: bytes) -> list[dict]:
    """RSS 2.0 → [{title, desc, day, link, press}] (press 는 Google 뉴스의 <source> 언론사, 없으면 '')"""
    out = []
    for it in ET.fromstring(data).iter("item"):
        out.append({"title": _clean(it.findtext("title")), "desc": _clean(it.findtext("description")),
                    "day": parse_day(it.findtext("pubDate")), "link": (it.findtext("link") or "").strip(),
                    "press": _clean(it.findtext("source"))})
    return out


def title_key(title: str, press: str = "") -> str:
    """같은 기사인지 볼 제목 열쇠: Google 뉴스 제목 끝의 ' - 언론사' 를 떼고 띄어쓰기·문장부호를 무시"""
    t = title or ""
    if press and t.endswith(" - " + press):
        t = t[: -len(press) - 3]
    return re.sub(r"[\s\W_]+", "", t).lower()


def _title_key(title: str) -> str:   # 옛 이름 (테스트·다른 곳 호환)
    return title_key(title)


def fetch_all(feeds=None, log=None) -> list[dict]:
    """모든 피드의 기사. 한 피드가 실패해도 나머지는 계속 (log(이름, 오류) 로 알림).
    같은 기사가 여러 피드에 실리므로(전자신문 SW·AI·보안 등) 링크나 제목이 같으면 한 번만 넣는다.
    그러지 않으면 기사 1건이 피드 3곳에 실린 것만으로 '기사 3건 이상' 기준을 넘는다.
    각 기사에 source(피드 이름)를 붙인다"""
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
            if name in IT_ONLY and not it_title(it["title"]):
                continue
            keys = {("t", title_key(it["title"]))} if it["title"] else set()
            if it["link"]:
                keys.add(("l", it["link"]))
            if keys & seen:
                continue
            seen |= keys
            items.append({**it, "source": name, "press": it.get("press") or name.split()[0]})
    if feeds is None:                       # RSS 가 없는 곳: 누리집 게시판 목록 (개인정보위 보도자료)
        from . import pipc
        try:
            for it in pipc.recent():
                if ("l", it["link"]) not in seen:
                    seen.add(("l", it["link"]))
                    items.append(it)
        except Exception as e:
            if log:
                log(pipc.NAME, e)
    return items


# Google 뉴스 검색에 보내는 머리글: 'Mozilla/5.0' 한 단어는 프로그램 요청으로 보여 더 자주 막힘(429)
BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/131.0.0.0 Safari/537.36",
           "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8"}


def google_search(query: str, after: date | None = None, before: date | None = None, timeout: int = 30) -> list[dict]:
    """Google 뉴스 검색 RSS (최대 100건). after·before 는 기간(before 날은 빠짐).
    제목 끝의 ' - 언론사' 는 떼고 press 에 넣는다. 요약은 제목과 같은 말뿐이라 비운다.
    HTTP 오류(429 등)는 그대로 올려 보내 부르는 쪽이 멈출 수 있게 한다"""
    q = query + (f" after:{after:%Y-%m-%d}" if after else "") + (f" before:{before:%Y-%m-%d}" if before else "")
    data, _ = fetch(GOOGLE_URL.format(q=urllib.parse.quote(q)), headers=BROWSER, timeout=timeout, retries=2)
    out = []
    for it in parse_rss(data):
        press = it["press"]
        title = it["title"][: -len(press) - 3] if press and it["title"].endswith(" - " + press) else it["title"]
        out.append({**it, "title": title, "desc": "", "source": GOOGLE, "query": query})
    return out
