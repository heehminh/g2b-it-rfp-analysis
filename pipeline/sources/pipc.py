"""개인정보보호위원회 보도자료 (누리집 게시판 목록을 읽음 — RSS 가 없음, 2026-12-18 확인).

목록 한 쪽에 10건(번호·제목·작성부서·작성일), 일주일에 10건쯤. 요약은 상세 화면에만 있어 받지 않음(제목만, Google 뉴스와 같음).
리포트 '제도·지침 변화'에 가장 자주 나오는 기관이라 기사 말고 원문 보도자료도 쌓는다.
"""
import html
import re
from datetime import date

from .http import fetch

NAME = "개인정보보호위원회 보도자료"          # 첫 낱말이 언론사(press) → policy.actor 가 개인정보위로 봄
BASE = "https://www.pipc.go.kr"
LIST = BASE + "/np/cop/bbs/selectBoardList.do?bbsId=BS074&mCode=C020010000&pageIndex={page}"
_ROW = re.compile(r'<td class="boardTitle">\s*<a href="([^"]+)"[^>]*>(.*?)</a>\s*</td>\s*<td>([^<]*)</td>\s*'
                  r'<td>\s*(\d{4}-\d{2}-\d{2})\s*</td>', re.S)
RECENT_PAGES = 2                              # 평소 수집 때 읽는 쪽 수 (약 2주)


def parse_list(text: str) -> list[dict]:
    """목록 HTML → [{title, desc, day, link, press, source}]"""
    out = []
    for href, title, _dept, day in _ROW.findall(text):
        title = re.sub(r"<span[^>]*>.*?</span>", " ", title, flags=re.S)       # 'N'(새 글) 표시
        title = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", title))).strip()
        if not title:
            continue
        link = html.unescape(href)
        out.append({"title": title, "desc": "", "day": date.fromisoformat(day),
                    "link": link if link.startswith("http") else BASE + link,
                    "press": NAME.split()[0], "source": NAME})
    return out


def fetch_page(page: int = 1) -> list[dict]:
    data, _ = fetch(LIST.format(page=page), timeout=30)
    return parse_list(data.decode("utf-8", "replace"))


def recent(pages: int = RECENT_PAGES) -> list[dict]:
    out = []
    for p in range(1, pages + 1):
        out += fetch_page(p)
    return out


def backfill(since: date, until: date | None = None, save=None, progress=None, max_pages: int = 300) -> dict:
    """1쪽부터 since 보다 옛 글이 나올 때까지 읽어 save(items) 로 저장 → {"pages", "listed", "new"}"""
    got = {"pages": 0, "listed": 0, "new": 0}
    for p in range(1, max_pages + 1):
        rows = fetch_page(p)
        got["pages"] += 1
        if not rows:
            break
        keep = [r for r in rows if r["day"] >= since and (until is None or r["day"] <= until)]
        got["listed"] += len(keep)
        if keep and save:
            got["new"] += save(keep)
        if progress:
            progress(p, rows[-1]["day"], got["new"])
        if rows[-1]["day"] < since:
            break
    return got
