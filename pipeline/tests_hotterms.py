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
