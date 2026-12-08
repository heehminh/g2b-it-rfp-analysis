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
