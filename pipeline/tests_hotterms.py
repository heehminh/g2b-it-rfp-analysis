from datetime import date

from django.test import TestCase

from . import hotterms
from .models import Document, HotTerm, Notice, Project, Source
from .sources import news
from .tests import StaffMixin

RSS = """<?xml version="1.0"?><rss><channel><title>x</title>
<item><title><![CDATA[피지컬 AI 시대, RAG 도입 확산]]></title><description><![CDATA[<p>MCP &amp; LLM</p>]]></description>
<pubDate>Mon, 07 Dec 2026 09:00:00 +0900</pubDate></item></channel></rss>""".encode()


class ExtractTests(TestCase):
    def test_rss_parse(self):
        it = news.parse_rss(RSS)[0]
        self.assertEqual(it["title"], "피지컬 AI 시대, RAG 도입 확산")
        self.assertEqual(it["desc"], "MCP & LLM")
        self.assertEqual(it["day"], date(2026, 12, 7))

    def test_same_article_in_several_feeds_counts_once(self):
        """전자신문 SW·AI·보안 피드처럼 같은 기사가 여러 피드에 실려도 기사 1건으로 센다"""
        from unittest import mock

        def feed(*items):
            body = "".join(f"<item><title><![CDATA[{t}]]></title><link>{l}</link><description>d</description></item>"
                           for t, l in items)
            return (f'<?xml version="1.0"?><rss><channel>{body}</channel></rss>'.encode(), {})
        same = ("피지컬 AI 투자 확대", "https://x.kr/news/1")
        feeds = {"A": feed(same, ("피지컬 AI 로봇", "https://x.kr/news/2")),
                 "B": feed(same),                                                     # 같은 링크
                 "C": feed(("피지컬  AI 투자 확대 ", "https://x.kr/section/ai/1"))}     # 다른 링크, 같은 제목(공백만 다름)
        with mock.patch.object(news, "fetch", side_effect=lambda url, **kw: feeds[url]):
            items = news.fetch_all({"A": "A", "B": "B", "C": "C"})
        self.assertEqual(sorted(i["title"] for i in items), ["피지컬 AI 로봇", "피지컬 AI 투자 확대"])
        self.assertEqual(hotterms.rank(items, 2), [("피지컬 AI", 2, None)])   # 4번이 아니라 2번

    def test_extract(self):
        got = hotterms.extract("피지컬AI와 RAG, 있는 AI, CEO 발언, 오픈 AI, MOU 체결, AI 에이전트 플랫폼")
        self.assertIn("RAG", got)
        self.assertIn("피지컬 AI", got)
        self.assertNotIn("CEO", got)
        self.assertNotIn("MOU", got)
        self.assertNotIn("있는 AI", got)
        self.assertNotIn("오픈 AI", got)

    def test_rank_needs_min_articles_and_merges_spacing(self):
        items = [{"title": t, "desc": "", "day": date(2026, 12, d)} for d, t in
                 enumerate(["피지컬 AI 투자", "피지컬AI 로봇", "피지컬 AI 시장", "RAG 도입"], 1)]
        self.assertEqual(hotterms.rank(items, 3), [("피지컬 AI", 3, date(2026, 12, 3))])

    def test_save_keeps_status(self):
        hotterms.save([("RAG", 5, date(2026, 12, 1))])
        HotTerm.objects.filter(name="RAG").update(status=HotTerm.Status.IGNORED, aliases="검색증강생성")
        self.assertEqual(hotterms.save([("rag", 9, date(2026, 12, 2))]), (0, 1))
        t = HotTerm.objects.get()
        self.assertEqual((t.articles, t.status, t.aliases), (9, "ignored", "검색증강생성"))


class FinderTests(TestCase):
    """빠른 찾기(Finder)가 원래 정규식(compile_terms, re.I)과 같은 자리를 찾는지"""
    def test_same_as_regex(self):
        from . import glossary
        cases = [
            (["SDV"], "xSDV 와 sdv2 와 Sdv 차량"),             # 앞뒤가 영문자면 아님, 대소문자 무시
            (["피지컬 AI", "Physical AI"], "피지컬AI, physical   ai, 피지컬 AIs"),
            (["AX", "AI 전환"], "tax max AI  전환 AX"),       # 낱말 안의 ax 는 건너뜀
            (["ERP", "전사적 자원 관리"], "전사적자원관리(ERP)"),  # 같은 자리면 긴 별칭 우선
            (["RAG"], "없음"),
        ]
        for aliases, text in cases:
            rx = glossary.compile_terms([("t", aliases, "")])[0][2]
            m = rx.search(text)
            self.assertEqual(glossary.Finder(aliases).search(text.lower()), m and m.span(), (aliases, text))

    def test_cached_page_follows_status_change(self):
        from django.core.cache import cache
        cache.clear()
        HotTerm.objects.create(name="RAG", articles=5)
        p = Project.objects.create(key="k", name="지식검색 구축", org="OO공사")
        n = Notice.objects.create(source=Source.MANUAL, notice_no="1", title=p.name, project=p)
        Document.objects.create(notice=n, file_name="r.hwp", kind=Document.Kind.RFP, text="RAG 기반")
        self.assertEqual(hotterms.find_in_rfps_cached()[0]["n_projects"], 1)
        HotTerm.objects.update(status=HotTerm.Status.IGNORED)
        self.assertEqual(hotterms.find_in_rfps_cached(), [])  # 제외하면 캐시가 아니라 새로 계산


class RfpMatchTests(StaffMixin, TestCase):
    def setUp(self):
        super().setUp()
        HotTerm.objects.create(name="RAG", articles=5)
        HotTerm.objects.create(name="피지컬 AI", articles=8)
        HotTerm.objects.create(name="MOU", articles=7, status="ignored")
        p = Project.objects.create(key="k", name="업무포털 구축", org="OO공사")
        n = Notice.objects.create(source=Source.MANUAL, notice_no="1", title=p.name, project=p)
        Document.objects.create(notice=n, file_name="rfp.hwp", kind=Document.Kind.RFP,
                                text="생성형 AI와 검색증강생성 기반 지식검색. storage fragment 는 제외. MOU 체결")

    def test_find_in_rfps(self):
        res = {r["term"]: r for r in hotterms.find_in_rfps()}
        self.assertEqual(res["RAG"]["n_projects"], 1)   # 별칭 '검색증강생성' 으로 찾음
        self.assertEqual(res["피지컬 AI"]["n_projects"], 0)
        self.assertNotIn("MOU", res)                    # 제외한 용어

    def test_page(self):
        html = self.client.get("/trends/").content.decode()
        self.assertIn("업무포털 구축", html)
        self.assertIn("검색증강생성", html)


class HotTermManageTests(StaffMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.t = HotTerm.objects.create(name="DX", articles=4)

    def test_non_staff_forbidden(self):
        self.assertEqual(self.client.get("/manage/hot-terms/").status_code, 403)

    def test_staff_can_ignore_and_set_aliases(self):
        self.user.is_staff = True
        self.user.save()
        self.assertContains(self.client.get("/manage/hot-terms/"), "DX")
        self.client.post("/manage/hot-terms/", {"term": self.t.pk, "status": "ignored", "aliases": "디지털 전환 | 디지털전환"})
        self.t.refresh_from_db()
        self.assertEqual((self.t.status, self.t.aliases), ("ignored", "디지털 전환|디지털전환"))
        self.client.post("/manage/hot-terms/", {"term": self.t.pk, "status": "bogus", "aliases": ""})
        self.t.refresh_from_db()
        self.assertEqual(self.t.status, "ignored")  # 잘못된 상태는 무시

    def test_just_saved_row_is_highlighted(self):
        self.user.is_staff = True
        self.user.save()
        r = self.client.post("/manage/hot-terms/", {"term": self.t.pk, "status": "ignored", "aliases": "",
                                                    "back": "status=ignored&hl=999"})
        self.assertEqual(r["Location"], f"/manage/hot-terms/?status=ignored&hl={self.t.pk}")
        r = self.client.get(r["Location"])
        self.assertContains(r, f'<tr id="ht-{self.t.pk}" class="just-saved">')
        self.assertNotContains(r, "hl=")           # 다음 저장의 back 에는 이전 표시가 남지 않음


class NewsArticleTests(TestCase):
    """IT 뉴스 기사 저장 (articles·sources.news)"""

    def test_parse_day_formats(self):
        self.assertEqual(news.parse_day("Mon, 07 Dec 2026 09:00:00 +0900"), date(2026, 12, 7))
        self.assertEqual(news.parse_day("2026-12-15 14:05:23"), date(2026, 12, 15))       # 한국 언론 CMS 형식
        self.assertEqual(news.parse_day("Mon, 14 Dec 2026 19:30:00 GMT"), date(2026, 12, 15))   # GMT → 한국 날짜
        self.assertIsNone(news.parse_day(""))
        self.assertIsNone(news.parse_day("언젠가"))
        self.assertEqual(news.parse_day("금, 18 12월 2026 12:00:00 KST"), date(2026, 12, 18))   # 행안부 보도자료 RSS

    def test_ministry_press_feeds_keep_only_it_titles_and_drop_hwp_json(self):
        """T-7: 행안부·조달청 보도자료는 IT 말이 든 제목만, 영어판은 뺌. 요약 속 한글 편집기 주석(수만 자)은 지움"""
        from unittest import mock
        desc = "<![CDATA[<div><b>- 공공데이터 개방 확대</b></div><!--[data-hwpjson]{<br />\"documentPr\": {<br />\"dn\": \"test.hwp\"}-->본문]]>"
        body = "".join(f"<item><title><![CDATA[{t}]]></title><link>https://m.kr/{i}</link><description>{desc}</description>"
                       f"<pubDate>금, 18 12월 2026 12:00:00 KST</pubDate></item>"
                       for i, t in enumerate(["인공지능(AI) 시대 필수 경쟁력, 공공데이터", "12월 가뭄 예·경보 발표",
                                              "PPS Expands Global Cooperation through Digital Procurement"]))
        data = (f'<?xml version="1.0"?><rss><channel>{body}</channel></rss>'.encode(), {})
        with mock.patch.object(news, "fetch", return_value=data):
            moi = news.fetch_all({"행정안전부 보도자료": "x"})
            other = news.fetch_all({"테크M": "x"})
        self.assertEqual([(i["title"], i["press"], i["day"]) for i in moi],
                         [("인공지능(AI) 시대 필수 경쟁력, 공공데이터", "행정안전부", date(2026, 12, 18))])
        self.assertEqual(moi[0]["desc"], "- 공공데이터 개방 확대 본문")
        self.assertEqual(len(other), 3)                                                  # IT 매체는 거르지 않음

    def test_pipc_press_list_is_read_like_a_feed(self):
        """개인정보위는 RSS 가 없어 누리집 보도자료 목록을 읽음 (평소 수집 2쪽, --pipc-since 로 지난 것)"""
        from unittest import mock
        from .sources import pipc

        def page(*rows):
            body = "".join(f'<tr><td> {n} </td><td class="boardTitle"> <a href="/np/cop/bbs/selectBoardArticle.do?bbsId=BS074&amp;mCode=C020010000&amp;nttId={n}">'
                           f' {t} <span class="new">N</span> </a> </td> <td>신기술개인정보과</td> <td>{d}</td><td></td><td>1</td></tr>'
                           for n, t, d in rows)
            return (f"<table class=\"board\"><tbody>{body}</tbody></table>".encode(), {})
        pages = {1: page((3, "기술환경 변화 등을 알기 쉽게 반영한 안전조치 안내서 개정", "2026-11-04"),
                         (2, "개인정보위, 스마트 글래스 이용 시 유의사항 당부", "2026-10-09")),
                 2: page((1, "옛 보도자료", "2026-09-30")), 3: page()}
        with mock.patch.object(pipc, "fetch", side_effect=lambda url, **kw: pages[int(url.rsplit("=", 1)[1])]):
            got = pipc.fetch_page(1)
            self.assertEqual((got[0]["title"], got[0]["day"], got[0]["press"], got[0]["source"]),
                             ("기술환경 변화 등을 알기 쉽게 반영한 안전조치 안내서 개정", date(2026, 11, 4),
                              "개인정보보호위원회", "개인정보보호위원회 보도자료"))
            self.assertEqual(got[0]["link"], "https://www.pipc.go.kr/np/cop/bbs/selectBoardArticle.do?bbsId=BS074&mCode=C020010000&nttId=3")
            saved = []
            r = pipc.backfill(date(2026, 10, 1), save=lambda items: saved.extend(items) or len(items))
            self.assertEqual((r["pages"], r["new"]), (2, 2))                            # 2쪽에서 10월 1일보다 옛 글 → 멈춤
            with mock.patch.object(news, "fetch", return_value=(b'<?xml version="1.0"?><rss><channel></channel></rss>', {})):
                items = news.fetch_all()                                                  # 평소 수집에 들어감
        self.assertEqual(sum(i["source"] == pipc.NAME for i in items), 3)

    def test_title_key_drops_google_press_tail(self):
        self.assertEqual(news.title_key("'모두의 AI' 15일 출시 - 경향신문", "경향신문"), news.title_key("'모두의 AI'  15일 출시!"))

    def test_google_search_strips_press(self):
        from unittest import mock
        rss = ('<?xml version="1.0"?><rss><channel><item><title>피클 120만명 돌파 - 매일일보</title><link>https://news.google.com/a</link>'
               '<pubDate>Mon, 14 Dec 2026 19:30:00 GMT</pubDate><description>&lt;a&gt;피클 120만명 돌파&lt;/a&gt; 매일일보</description>'
               '<source url="https://www.m-i.kr">매일일보</source></item></channel></rss>').encode()
        with mock.patch.object(news, "fetch", return_value=(rss, {})) as f:
            got = news.google_search("피클 에이전트", date(2026, 12, 1), date(2026, 12, 8))
        self.assertIn("after%3A2026-12-01", f.call_args[0][0])
        self.assertEqual(got[0]["title"], "피클 120만명 돌파")
        self.assertEqual((got[0]["press"], got[0]["desc"], got[0]["query"], got[0]["day"]),
                         ("매일일보", "", "피클 에이전트", date(2026, 12, 15)))

    def test_catchup_days_after_pc_off(self):
        """주말·휴가로 PC 를 끈 뒤 첫 수집은 마지막으로 Google 뉴스를 받은 날부터 다시 봄 (2~14일)"""
        from datetime import datetime, timedelta
        from unittest import mock
        from django.utils import timezone
        from . import articles
        from .models import NewsArticle
        today = date(2026, 12, 21)   # 월요일
        self.assertEqual(articles.catchup_days(today), 2)   # 받은 적 없음
        a = NewsArticle.objects.create(title="t", link="https://g/1", title_key="t", source=news.GOOGLE,
                                       query="인공지능", day=date(2026, 12, 18))
        for fetched, want in [(date(2026, 12, 18), 4), (date(2026, 12, 21), 2), (date(2026, 11, 1), 14)]:
            NewsArticle.objects.filter(pk=a.pk).update(
                fetched=timezone.make_aware(datetime.combine(fetched, datetime.min.time()) + timedelta(hours=9)))
            self.assertEqual(articles.catchup_days(today), want, fetched)
        NewsArticle.objects.filter(pk=a.pk).update(
            fetched=timezone.make_aware(datetime(2026, 12, 18, 9)))   # 금요일에 마지막으로 받음
        with mock.patch.object(articles, "queries", return_value=["인공지능"]), \
                mock.patch.object(articles.news, "fetch_all", return_value=[]), \
                mock.patch.object(articles, "_google", return_value=[]) as g, \
                mock.patch.object(articles.time, "sleep"):
            r = articles.collect(today=today, reports=False)
        self.assertEqual(r["days"], 4)
        self.assertEqual(g.call_args[0][1], date(2026, 12, 17))   # 금요일 전날부터 검색

    def test_save_items_skips_same_link_or_title(self):
        from . import articles
        from .models import NewsArticle
        a = {"title": "피지컬 AI 투자 확대", "desc": "d", "link": "https://x.kr/1", "day": date(2026, 12, 1), "source": "A"}
        self.assertEqual(articles.save_items([a]), 1)
        again = [a, dict(a, link="https://x.kr/other"),                                   # 같은 제목, 다른 링크
                 {"title": "피지컬 AI 투자 확대 - 블로터", "press": "블로터", "link": "https://news.google.com/z",
                  "source": news.GOOGLE},                                                  # Google 뉴스 꼬리만 다름
                 dict(a, title="다른 기사", link="https://x.kr/1"),                        # 같은 링크
                 {"title": "날짜 없는 기사", "link": "https://x.kr/3", "source": "A"}]
        self.assertEqual(articles.save_items(again, today=date(2026, 12, 15)), 1)
        self.assertEqual(NewsArticle.objects.count(), 2)
        self.assertEqual(NewsArticle.objects.get(title="날짜 없는 기사").day, date(2026, 12, 15))   # 날짜를 모르면 수집한 날

    def test_rank_ignores_term_of_its_own_search_query(self):
        """'피클 에이전트' 로 모은 기사는 '피클 에이전트'·그 안의 말을 세지 않는다 (검색어가 스스로 용어를 살리지 않게)"""
        items = [{"title": f"RAG 와 피지컬 AI {i}", "desc": "", "day": date(2026, 12, i), "query": "피지컬 AI"} for i in (1, 2, 3)]
        self.assertEqual(hotterms.rank(items, 3), [("RAG", 3, date(2026, 12, 3))])

    def test_backfill_splits_full_windows(self):
        from unittest import mock
        from . import articles
        calls = []

        def fake(q, after, before):
            calls.append((after, before))
            n = 100 if (before - after).days > 2 else 5
            return [{"title": f"{q} {after} {before} {i}", "link": f"https://x/{after}{before}{i}", "day": after,
                     "source": news.GOOGLE, "query": q} for i in range(n)]
        with mock.patch.object(articles.news, "google_search", side_effect=fake):
            r = articles.backfill(date(2026, 12, 1), date(2026, 12, 7), step=7, qs=["AI"], split=True, pause=0, resume=False)
            self.assertEqual(calls[0], (date(2026, 12, 1), date(2026, 12, 8)))
            self.assertGreater(len(calls), 1)
            calls.clear()
            articles.backfill(date(2026, 12, 1), date(2026, 12, 7), step=7, qs=["AI"], pause=0, resume=False)   # split 없으면 한 번
            self.assertEqual(len(calls), 1)
        self.assertGreater(r["new"], 100)
        self.assertFalse(r["blocked"])

    def test_backfill_newest_first_resume_and_stop_when_blocked(self):
        import tempfile
        import urllib.error
        from pathlib import Path
        from unittest import mock
        from . import articles
        self.assertEqual(articles.windows(date(2026, 11, 1), date(2026, 11, 20), 7),
                         [(date(2026, 11, 15), date(2026, 11, 21)), (date(2026, 11, 8), date(2026, 11, 15)),
                          (date(2026, 11, 1), date(2026, 11, 8))])
        calls, block = [], {"at": 3}

        def fake(q, after, before):
            calls.append((q, after))
            if len(calls) == block["at"]:
                raise urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
            return [{"title": f"{q} {after}", "link": f"https://x/{q}{after}", "day": after, "source": news.GOOGLE}]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(articles, "_done_path", lambda: Path(tmp) / "done.json"), \
                mock.patch.object(articles.news, "google_search", side_effect=fake):
            r = articles.backfill(date(2026, 11, 1), date(2026, 11, 20), 7, ["A", "B"], pause=0, backoff=0, tries=1)
            self.assertTrue(r["blocked"])
            self.assertEqual((r["new"], r["requests"]), (2, 2))          # 첫 기간(A·B)을 받고 둘째 기간에서 막힘
            self.assertEqual(calls[:2], [("A", date(2026, 11, 15)), ("B", date(2026, 11, 15))])
            calls.clear()
            block["at"] = 0                                                 # 다음 실행에서는 막히지 않게
            r = articles.backfill(date(2026, 11, 1), date(2026, 11, 20), 7, ["A", "B"], pause=0, backoff=0, tries=1)
            self.assertNotIn(("A", date(2026, 11, 15)), calls)               # 다 받은 (검색어, 기간)은 건너뜀
            self.assertFalse(r["blocked"])
            self.assertEqual(r["requests"], 4)

    def test_backfill_waits_for_db_lock_then_stops_cleanly(self):
        """제안요청서 받기 등이 DB 를 붙잡아 'database is locked' 이면 같은 기사로 다시 저장. 끝내 안 되면 죽지 않고 locked 로 멈춤"""
        import tempfile
        from pathlib import Path
        from unittest import mock
        from django.db import OperationalError
        from . import articles
        real, fails = articles.save_items, {"n": 2}

        def flaky(items, today=None):
            if fails["n"]:
                fails["n"] -= 1
                raise OperationalError("database is locked")
            return real(items, today)

        def fake(q, after, before):
            return [{"title": f"{q} {after}", "link": f"https://x/{q}{after}", "day": after, "source": news.GOOGLE}]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(articles, "_done_path", lambda: Path(tmp) / "done.json"), \
                mock.patch.object(articles.news, "google_search", side_effect=fake), \
                mock.patch.object(articles, "save_items", side_effect=flaky), mock.patch.object(articles.time, "sleep") as sl:
            logs = []
            r = articles.backfill(date(2026, 11, 1), date(2026, 11, 7), 7, ["A"], pause=0, log=lambda n, e: logs.append(n))
            self.assertEqual((r["new"], r["locked"]), (1, False))       # 두 번 잠겼다가 세 번째에 저장
            self.assertEqual(logs, ["DB", "DB"])
            self.assertIn(mock.call(articles.LOCK_WAIT), sl.call_args_list)

            fails["n"] = 99                                              # 끝내 잠겨 있음
            r = articles.backfill(date(2026, 11, 8), date(2026, 11, 14), 7, ["A"], pause=0)
            self.assertTrue(r["locked"])
            self.assertNotIn("A|2026-11-08|2026-11-15", articles._load_done())   # 다음 실행 때 그 기간을 다시 받음
            self.assertIn("A|2026-11-01|2026-11-08", articles._load_done())
        with mock.patch.object(articles, "save_items", side_effect=OperationalError("no such table")):
            with self.assertRaises(OperationalError):                   # 잠김이 아닌 DB 오류는 그대로 알림
                articles.save_retry([{}], wait=0)

    def test_backfill_cooldown_keeps_going_after_block(self):
        """fetch_news --since: 막혀도 멈추지 않고 쉬었다 같은 (검색어, 기간)부터 다시. 쉴 때마다 두 배, 받으면 처음 값으로"""
        import tempfile
        import urllib.error
        from pathlib import Path
        from unittest import mock
        from . import articles
        calls, blocks = [], {"left": 2}

        def fake(q, after, before):
            calls.append((q, after))
            if len(calls) == 2 and blocks["left"]:
                blocks["left"] -= 1
                calls.pop()
                raise urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
            return [{"title": f"{q} {after}", "link": f"https://x/{q}{after}", "day": after, "source": news.GOOGLE}]
        logs = []
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(articles, "_done_path", lambda: Path(tmp) / "done.json"), \
                mock.patch.object(articles.news, "google_search", side_effect=fake), mock.patch.object(articles.time, "sleep") as sl:
            r = articles.backfill(date(2026, 11, 1), date(2026, 11, 14), 7, ["A", "B"], pause=0, backoff=0, tries=1,
                                  cooldown=600, log=lambda n, e: logs.append(str(e)))
        self.assertFalse(r["blocked"])
        self.assertEqual((r["cooldowns"], r["requests"], r["new"]), (2, 4, 4))   # 두 번 막혔지만 4칸 모두 받음
        self.assertEqual(calls[1], ("B", date(2026, 11, 8)))                     # 막힌 칸부터 다시
        self.assertEqual([c.args[0] for c in sl.call_args_list if c.args[0] >= 600], [600, 1200])
        self.assertIn("그 전까지 1번 받음", logs[0])
        self.assertIn("그 전까지 0번 받음", logs[1])

    def test_save_done_is_replaced_whole(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from . import articles
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(articles, "_done_path", lambda: Path(tmp) / "done.json"):
            articles._save_done({"A|1|2"})
            articles._save_done({"A|1|2", "B|1|2"})
            self.assertEqual(articles._load_done(), {"A|1|2", "B|1|2"})
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["done.json"])   # 임시 파일이 남지 않음

    def test_fetch_news_backfill_skips_when_another_runs(self):
        import io
        import tempfile
        from pathlib import Path
        from unittest import mock
        from django.core.management import call_command
        from . import articles
        from .management.commands import collect_daily
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(collect_daily, "log_dir", lambda: Path(tmp)), \
                mock.patch.object(articles, "backfill") as bf:
            held = collect_daily.Lock(Path(tmp) / "news_backfill.lock")
            self.assertTrue(held.acquire())
            out = io.StringIO()
            call_command("fetch_news", "--since", "2026-11-01", stdout=out)
            self.assertIn("이미 실행 중", out.getvalue())
            bf.assert_not_called()
            held.release()
            bf.return_value = {"new": 0, "requests": 0, "blocked": False, "locked": False, "cooldowns": 0}
            call_command("fetch_news", "--since", "2026-11-01", stdout=io.StringIO())
            self.assertEqual(bf.call_args.kwargs["cooldown"], 30 * 60)

    def test_backup_db_includes_wal_contents(self):
        """WAL 모드에서 아직 db 파일에 옮겨지지 않은(-wal 에만 있는) 내용도 백업에 들어감"""
        import sqlite3
        import tempfile
        from pathlib import Path
        from .management.commands.backup_db import backup
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "db.sqlite3", Path(tmp) / "db.bak"
            c = sqlite3.connect(src)
            self.assertEqual(c.execute("pragma journal_mode=wal").fetchone()[0], "wal")
            c.execute("pragma wal_autocheckpoint=0")
            c.execute("create table t(x)")
            c.execute("insert into t values (42)")
            c.commit()
            self.assertGreater((Path(tmp) / "db.sqlite3-wal").stat().st_size, 0)
            backup(src, dst)
            c.close()
            b = sqlite3.connect(dst)
            self.assertEqual(b.execute("select x from t").fetchall(), [(42,)])
            b.close()
            with self.assertRaises(FileExistsError):
                backup(src, dst)

    def test_define_uses_ask_model_and_skips_defined(self):
        import io
        from unittest import mock
        from django.conf import settings
        from django.core.management import call_command
        from . import llm, newstrend
        HotTerm.objects.create(name="에이전틱 OS", articles=5)
        HotTerm.objects.create(name="자율형 AI", articles=5, definition="사람이 적은 설명", definition_by="manual")
        HotTerm.objects.create(name="MOU", articles=5, status=HotTerm.Status.IGNORED)
        with mock.patch.object(llm, "available", return_value=True), \
                mock.patch.object(newstrend, "define_ai", return_value="기존 시스템에 AI 를 잇는 운영 체계.") as d:
            call_command("hot_terms", "--define", stdout=io.StringIO())
        self.assertEqual([(c.args[0].name, c.args[1]) for c in d.call_args_list], [("에이전틱 OS", settings.ASK_MODEL)])
        h = HotTerm.objects.get(name="에이전틱 OS")
        self.assertEqual((h.definition, h.definition_by), ("기존 시스템에 AI 를 잇는 운영 체계.", "ai"))

    def test_queries_include_approved_terms_once(self):
        from . import articles
        HotTerm.objects.create(name="피클", search="피클 에이전트", status=HotTerm.Status.APPROVED)
        HotTerm.objects.create(name="MCP", status=HotTerm.Status.APPROVED)
        HotTerm.objects.create(name="통해 AI")                                   # 자동 상태는 검색하지 않음
        qs = articles.queries()
        self.assertEqual(qs.count("피클 에이전트"), 1)
        self.assertIn("MCP", qs)
        self.assertNotIn("통해 AI", qs)


class ExactAliasTests(TestCase):
    """<피클> 꺾쇠 별칭: 낱말로만 찾음 (해피클릭·뮤즈온 ✗, 피클은·'피클' ✓)"""
    def test_exact_alias_regex_and_finder_agree(self):
        from . import glossary
        cases = [("<피클>", "2026년 기업지원 해피클릭 홈페이지", None),
                 ("<피클>", "AI 에이전트 피클은 120만명", (8, 10)),
                 ("<피클>", "‘피클’ 질주", (1, 3)),
                 ("<뮤즈>", "뮤지션 육성지원(뮤즈온)", None),
                 ("<뮤즈>", "메타 뮤즈 상륙", (3, 5))]
        for alias, text, span in cases:
            rx = glossary.compile_terms([("t", [alias], "")])[0][2]
            m = rx.search(text)
            self.assertEqual(m and m.span(), span, (alias, text))
            self.assertEqual(glossary.Finder([alias]).search(text.lower()), span, (alias, text))

    def test_extract_quoted_names_and_noise(self):
        self.assertEqual(hotterms.extract("‘뮤즈’ 46만명·‘피클’ 120만명 돌파"), {"뮤즈", "피클"})
        self.assertIn("모두의 AI", hotterms.extract("'모두의 AI' 15일 출시"))
        self.assertEqual(hotterms.extract("“막을까 열까” 커지는 딜레마, 통해 AI 확산"), set())
        self.assertTrue(hotterms.is_noise("통해 AI"))
        self.assertFalse(hotterms.is_noise("피지컬 AI"))

    def test_new_short_korean_term_gets_exact_alias_and_active_terms_respects_it(self):
        hotterms.save([("피클", 5, date(2026, 12, 14))])
        t = HotTerm.objects.get(name="피클")
        self.assertEqual(t.aliases, "<피클>")
        self.assertEqual(dict((n, a) for n, a, _c in hotterms.active_terms())["피클"], ["<피클>"])   # 맨 이름은 더하지 않음


class NewsCloudTests(StaffMixin, TestCase):
    def setUp(self):
        super().setUp()
        from .models import NewsArticle
        self.t = HotTerm.objects.create(name="피클", aliases="<피클>", status=HotTerm.Status.APPROVED)
        HotTerm.objects.create(name="RAG")
        HotTerm.objects.create(name="통해 AI")                      # 잡음 꼴은 워드클라우드에서 뺌
        HotTerm.objects.create(name="MOU", status=HotTerm.Status.IGNORED)
        rows = [("피클 이용자 120만", date(2026, 12, 3)), ("AI 에이전트 피클 차단", date(2026, 12, 5)),
                ("해피클릭 홈페이지", date(2026, 12, 6)), ("RAG 도입", date(2026, 12, 7)), ("RAG 확산", date(2026, 12, 8)),
                ("RAG 기초", date(2026, 11, 9)), ("통해 AI 확산 MOU", date(2026, 12, 9)), ("통해 AI 바람 MOU", date(2026, 12, 10))]
        for i, (title, day) in enumerate(rows):
            NewsArticle.objects.create(title=title, link=f"https://x/{i}", title_key=f"k{i}", source="A", press="매체", day=day)

    def test_cloud(self):
        from . import newstrend
        c = newstrend.cloud(date(2026, 12, 1), rfp_counts={"RAG": 4})
        by = {r["k"]: r for r in c["terms"]}
        self.assertEqual(set(by), {"피클", "RAG"})
        self.assertEqual((by["피클"]["cur"], by["피클"]["prev"]), (2, 0))   # 해피클릭은 세지 않음
        self.assertEqual(by["피클"]["trend"], "hold")                     # 같은 방식(Google 기본 검색어) 지난달 기사가 적어 비교 보류
        self.assertEqual((by["RAG"]["cur"], by["RAG"]["prev"], by["RAG"]["rfp"]), (2, 1, 4))
        self.assertIn("AI 에이전트", by["피클"]["definition"])                         # 기본 설명
        self.assertEqual(by["피클"]["articles"][0]["title"], "AI 에이전트 피클 차단")     # 최근 기사 먼저
        self.assertEqual((c["articles"], c["prev_articles"]), (7, 1))
        self.assertEqual(len(newstrend.cloud_rows(c)), 2)

    def test_term_page_and_report_page(self):
        from . import report
        from .models import Report
        r = self.client.get("/trends/term", {"word": "피클", "month": "2026-12"})
        self.assertContains(r, "피클 이용자 120만")
        self.assertNotContains(r, "해피클릭 홈페이지")
        self.assertContains(r, "기본 설명")
        Report.objects.create(month="2026-12", data=report.build("2026-12"))
        page = self.client.get("/report/", {"month": "2026-12"}).content.decode()
        self.assertIn("IT 산업 동향 키워드", page)
        self.assertIn('href="/trends/term?word=%ED%94%BC%ED%81%B4&amp;month=2026-12"', page)   # 번호 대신 용어 이름
        r = self.client.get(f"/trends/term/{self.t.pk}/?month=2026-12")                            # 예전 번호 주소는 새 주소로
        self.assertRedirects(r, "/trends/term?word=%ED%94%BC%ED%81%B4&month=2026-12", status_code=301)
        r = self.client.get("/trends/term/", {"term": "피클", "month": "2026-12"})                # 잠깐 쓰던 ?term= 주소도
        self.assertRedirects(r, "/trends/term?word=%ED%94%BC%ED%81%B4&month=2026-12", status_code=301)
        self.assertEqual(self.client.get("/trends/term", {"word": "없는말"}).status_code, 404)
        self.assertEqual(self.client.get("/trends/term").status_code, 404)
        self.assertIn('role="tooltip"', page)

    def test_tooltip_has_icon_link_not_text(self):
        from . import report
        from .models import Report
        Report.objects.create(month="2026-12", data=report.build("2026-12"))
        page = self.client.get("/report/", {"month": "2026-12"}).content.decode()
        self.assertIn('class="wc-go"', page)
        self.assertIn('aria-label="피클 용어 화면으로"', page)
        self.assertNotIn("용어 화면에서 자세히", page)

    def test_only_staff_removes_term_and_saved_report_drops_it(self):
        from . import report
        from .models import Report
        Report.objects.create(month="2026-12", data=report.build("2026-12"))
        r = self.client.get("/trends/term", {"word": "피클", "month": "2026-12"})
        self.assertNotContains(r, "이 용어 제거")                                   # 직원은 버튼이 안 보이고
        self.client.post("/trends/term/remove", {"word": "피클", "month": "2026-12"})
        self.t.refresh_from_db()
        self.assertEqual(self.t.status, HotTerm.Status.APPROVED)                     # 보내도 안 바뀜
        self.user.is_staff = True
        self.user.save()
        r = self.client.get("/trends/term", {"word": "피클", "month": "2026-12"})
        self.assertContains(r, "이 용어 제거")
        r = self.client.post("/trends/term/remove", {"word": "피클", "month": "2026-12"})
        self.assertRedirects(r, "/report/?month=2026-12", fetch_redirect_response=False)
        self.t.refresh_from_db()
        self.assertEqual(self.t.status, HotTerm.Status.IGNORED)
        page = self.client.get("/report/", {"month": "2026-12"}).content.decode()   # 이미 저장한 리포트에서도 빠짐
        self.assertNotIn("word=%ED%94%BC%ED%81%B4", page)
        self.assertIn(">RAG<", page)
        r = self.client.get("/trends/term", {"word": "피클"})
        self.assertContains(r, "제외된 용어")
        self.assertNotContains(r, "이 용어 제거")

    def test_staff_adds_term_and_definition(self):
        self.user.is_staff = True
        self.user.save()
        self.client.post("/manage/hot-terms/", {"action": "add", "name": "뮤즈", "aliases": "", "search": "메타 뮤즈",
                                                "definition": "메타의 AI 에이전트", "status": "approved"})
        t = HotTerm.objects.get(name="뮤즈")
        self.assertEqual((t.aliases, t.search, t.definition, t.definition_by, t.status),
                         ("<뮤즈>", "메타 뮤즈", "메타의 AI 에이전트", "manual", "approved"))
        r = self.client.post("/manage/hot-terms/", {"action": "add", "name": "뮤즈", "status": "approved"})
        self.assertEqual(HotTerm.objects.filter(name="뮤즈").count(), 1)                # 같은 이름은 더하지 않음
        self.client.post("/manage/hot-terms/", {"term": t.pk, "status": "approved", "aliases": "<뮤즈>", "search": "", "definition": ""})
        t.refresh_from_db()
        self.assertEqual((t.definition, t.definition_by), ("", ""))
        self.assertContains(self.client.get("/manage/hot-terms/", {"q": "뮤즈"}), "메타 뮤즈" if t.search else "뮤즈")


class CloudTrendTests(TestCase):
    """늘었나·줄었나는 두 달 모두 Google 뉴스 기본 검색어로 모은 기사 안의 비중으로만 본다 (RSS 는 최근 달에만 있음)"""
    def test_trend_uses_same_method_articles_and_skips_own_query(self):
        from unittest import mock
        from . import newstrend
        from .models import NewsArticle
        HotTerm.objects.create(name="RAG", status=HotTerm.Status.APPROVED)
        HotTerm.objects.create(name="MCP")
        rows = []
        for m, n_rag, n_mcp in ((11, 2, 2), (12, 2, 6)):
            for i in range(20):
                title = "RAG 소식" if i < n_rag else ("MCP 소식" if i < n_rag + n_mcp else "기타 소식")
                rows.append(NewsArticle(title=f"{title} {m}-{i}", link=f"g{m}{i}", title_key=f"g{m}{i}", source="Google 뉴스",
                                        query="인공지능", day=date(2026, m, 1 + i)))
        for i in range(10):   # 12월에만 있는 RSS 기사: 크기에는 넣지만 늘었나 비교에는 안 씀
            rows.append(NewsArticle(title=f"RAG 확산 {i}", link=f"r{i}", title_key=f"r{i}", source="블로터", day=date(2026, 12, 3)))
        for i in range(5):    # RAG 로 검색해 모은 기사: 세지 않음
            rows.append(NewsArticle(title=f"RAG 검색 {i}", link=f"q{i}", title_key=f"q{i}", source="Google 뉴스", query="RAG",
                                    day=date(2026, 12, 4)))
        NewsArticle.objects.bulk_create(rows)
        with mock.patch.object(newstrend, "CMP_MIN", 10):
            c = newstrend.cloud(date(2026, 12, 1), rfp_counts={})
        by = {r["k"]: r for r in c["terms"]}
        self.assertEqual((by["RAG"]["cur"], by["RAG"]["cmp_cur"], by["RAG"]["cmp_prev"], by["RAG"]["trend"]), (12, 2, 2, "same"))
        self.assertEqual((by["MCP"]["cmp_cur"], by["MCP"]["cmp_prev"], by["MCP"]["trend"]), (6, 2, "up"))
        self.assertEqual((c["cmp_articles"], c["cmp_prev_articles"]), (20, 20))


class WeekTermsTests(StaffMixin, TestCase):
    """업계 동향 용어 화면의 '이번 주 뜨는 용어' (최근 7일 vs 그 앞 7일, 같은 방식 기사만 비교)"""

    def setUp(self):
        super().setUp()
        from .models import NewsArticle
        HotTerm.objects.create(name="RAG")
        HotTerm.objects.create(name="피클", aliases="<피클>")
        HotTerm.objects.create(name="MCP")
        HotTerm.objects.create(name="NPU")
        self.n = 0

        def add(title, day, source="Google 뉴스", query="인공지능"):
            self.n += 1
            NewsArticle.objects.create(title=title, link=f"https://x/{self.n}", title_key=f"k{self.n}", source=source,
                                       query=query, press="매체", day=day)
        for i in range(10):                                   # 두 주 모두 비교 기사 10건씩
            add(f"그 앞 주 기사 {i}" + (" RAG" if i < 2 else "") + (" MCP" if i < 5 else ""), date(2026, 12, 3 + i % 5))
            add(f"이번 주 기사 {i}" + (" RAG" if i < 6 else "") + (" 피클" if i < 3 else "") + (" MCP" if i < 5 else ""),
                date(2026, 12, 10 + i % 5))
        for i in range(5):                                    # 매체 RSS 는 이번 주에만 있음 → 비교에 안 넣음
            add(f"RSS NPU 기사 {i}", date(2026, 12, 12), source="전자신문 IT", query="")

    def test_week_rising_and_new_only(self):
        from . import newstrend
        w = newstrend.week(date(2026, 12, 15))
        by = {r["k"]: r for r in w["rows"]}
        self.assertEqual((w["articles"], w["prev_articles"]), (10, 10))
        self.assertEqual(set(by), {"RAG", "피클"})              # MCP 는 그대로(5→5), NPU 는 RSS 에만 있어 뺌
        self.assertEqual((by["RAG"]["prev"], by["RAG"]["cur"], by["RAG"]["x"], by["RAG"]["new"]), (2, 6, 3.0, False))
        self.assertTrue(by["피클"]["new"])
        self.assertEqual(w["rows"][0]["k"], "RAG")              # 많이 는 순
        self.assertEqual(w["window"], ["2026-12-09", "2026-12-15"])

    def test_trends_page_shows_week_and_removed_term_disappears(self):
        from unittest import mock
        from . import newstrend
        real = newstrend.week
        with mock.patch.object(newstrend, "week", lambda: real(date(2026, 12, 15))):
            newstrend.week_forget()
            page = self.client.get("/trends/").content.decode()
            self.assertIn("이번 주 뜨는 용어", page)
            self.assertIn('href="/trends/term?word=RAG"', page)
            self.user.is_staff = True
            self.user.save()
            self.client.post("/trends/term/remove", {"word": "RAG"})
            page = self.client.get("/trends/").content.decode()
            self.assertNotIn('href="/trends/term?word=RAG"', page)


class NoiseTermTests(TestCase):
    """MBC·RAN 같은 회사·방송사 이름이나 뜻 모르는 짧은 약어는 화면에서 자동으로 숨김"""

    def test_is_noise_term(self):
        mk = lambda name, **kw: HotTerm.objects.create(name=name, **kw)
        self.assertTrue(hotterms.is_noise_term(mk("MBC")))                     # 제외 목록
        self.assertTrue(hotterms.is_noise_term(mk("RAN")))
        self.assertTrue(hotterms.is_noise_term(mk("XYZ")))                     # 뜻 모르는 짧은 약어
        self.assertFalse(hotterms.is_noise_term(mk("HBM")))                    # 기본 설명이 있는 기술 약어
        self.assertFalse(hotterms.is_noise_term(mk("QWE", definition="어떤 기술")))   # 관리자가 설명을 적으면 보임
        self.assertFalse(hotterms.is_noise_term(mk("ABC", status=HotTerm.Status.APPROVED)))   # 승인하면 보임
        self.assertFalse(hotterms.is_noise_term(mk("AIDC")))                   # 4자 이상은 그대로
        self.assertTrue(hotterms.is_noise_term(mk("통해 AI")))
        self.assertNotIn("MBC", [t[0] for t in hotterms.active_terms()])
        self.assertIn("HBM", [t[0] for t in hotterms.active_terms()])
        from . import newstrend
        self.assertEqual({t["name"] for t in newstrend.terms()} & {"MBC", "RAN", "XYZ"}, set())
        self.assertEqual(hotterms.extract("MBC 뉴스, RAN 장비 공급"), set())   # 앞으로는 아예 안 뽑음
