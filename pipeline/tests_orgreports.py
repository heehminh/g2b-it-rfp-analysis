"""유관기관 보고서 (ITFIND RSS → OrgReport) 수집과 리포트 1부·용어 화면 연결"""
from datetime import date
from unittest import mock

from django.test import TestCase

from . import articles, newstrend, orgreports
from .models import HotTerm, NewsArticle, OrgReport
from .sources import itfind
from .tests import StaffMixin


def rss(*items):
    """items: (번호, 제목, 요약, 기관, 날짜 'Fri, 11 Dec 2026', guid)"""
    body = "".join(
        f"<item><title>{t}</title><link>http://www.itfind.or.kr/admin/getFile.htm?identifier={i}</link>"
        f"<description>{d}</description><pubDate>{day} 00:00:00 GMT</pubDate><guid>{g}</guid>"
        f"<dc:creator>{p}</dc:creator><dc:date>2026-12-11T00:00:00Z</dc:date></item>"
        for i, t, d, p, day, g in items)
    return (f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f"<channel><title>ITFIND</title>{body}</channel></rss>").encode()


SPOT = ("02-001-261211-000001", "행동하는 AI 시대, 새로운 통제 기술의 부상 [ICT SPOT ISSUE]",
        "ㅁ AI 에이전트의 확산과​ 통제 문제", "정보통신기획평가원", "Fri, 11 Dec 2026",
        "https://www.itfind.or.kr/admin/getStreamDocsRegi.htm?identifier=02-001-261211-000001")
KPMG = ("02-004-261202-000006", "2027년 국내 경제·산업 전망", "반도체 호황과 RAG 활용", "삼정KPMG 경제연구원",
        "Wed, 02 Dec 2026", "https://kpmg.com/kr/ko/insights/eri/2026/businessfocus-1201.html")
NOLINK = ("02-004-261203-000013", "물의 소리로 누수를 찾는 기술", "", "대한무역투자진흥공사", "Thu, 03 Dec 2026", "")


class ParseTests(TestCase):
    def test_parse_reads_publisher_strips_zero_width_and_picks_link(self):
        got = itfind.parse(rss(SPOT, KPMG, NOLINK), "periodical")
        a, b, c = got
        self.assertEqual((a["identifier"], a["publisher"], a["day"], a["kind"]),
                         ("02-001-261211-000001", "정보통신기획평가원", date(2026, 12, 11), "periodical"))
        self.assertNotIn("​", a["desc"])
        self.assertEqual(b["link"], KPMG[5])                                  # 외부 원문이 있으면 그 주소
        self.assertIn("getFile.htm?identifier=02-004-261203-000013", c["link"])   # guid 가 없으면 ITFIND 파일

    def test_fetch_all_dedups_across_feeds_and_keeps_first_kind(self):
        feeds = {"periodical": rss(SPOT), "trend": rss(KPMG), "all": rss(SPOT, KPMG, NOLINK)}

        def fake(url, **kw):
            alias = url.split("codeAlias=")[1].split("&")[0]
            if alias == "analysis":
                raise OSError("down")
            return feeds[alias], {}
        errors = []
        with mock.patch.object(itfind, "fetch", side_effect=fake):
            items = itfind.fetch_all(log=lambda n, e: errors.append(n))
        self.assertEqual([(i["identifier"][-6:], i["kind"]) for i in items],
                         [("000001", "periodical"), ("000006", "trend"), ("000013", "all")])
        self.assertEqual(errors, ["ITFIND 분석 리포트"])                       # 한 피드가 실패해도 나머지는 받음

    def test_save_items_skips_known_identifier(self):
        items = itfind.parse(rss(SPOT, KPMG), "trend")
        self.assertEqual(orgreports.save_items(items), 2)
        self.assertEqual(orgreports.save_items(items + itfind.parse(rss(NOLINK), "trend")), 1)
        self.assertEqual(OrgReport.objects.count(), 3)

    def test_news_collect_keeps_going_when_itfind_fails(self):
        with mock.patch.object(articles.news, "fetch_all", return_value=[]), \
                mock.patch.object(orgreports, "collect", side_effect=OSError("timeout")):
            r = articles.collect(google=False, log=lambda n, e: None)
        self.assertEqual((r["new"], r["reports"]), (0, 0))
        with mock.patch.object(articles.news, "fetch_all", return_value=[]), \
                mock.patch.object(itfind, "fetch", return_value=(rss(SPOT), {})):
            self.assertEqual(articles.collect(google=False)["reports"], 1)


class CloudLinkTests(StaffMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.t = HotTerm.objects.create(name="AI 에이전트", status=HotTerm.Status.APPROVED)
        HotTerm.objects.create(name="RAG")
        for i, (title, day) in enumerate([("AI 에이전트 확산", date(2026, 12, 3)), ("AI 에이전트 보안", date(2026, 12, 4)),
                                          ("RAG 도입", date(2026, 12, 5)), ("RAG 확산", date(2026, 12, 6))]):
            NewsArticle.objects.create(title=title, link=f"https://x/{i}", title_key=f"k{i}", source="A", press="매체", day=day)
        orgreports.save_items(itfind.parse(rss(SPOT, KPMG, NOLINK), "trend"))
        OrgReport.objects.create(identifier="old", title="AI 에이전트 지난달 보고서", publisher="NIA", kind="trend",
                                 link="https://x/old", day=date(2026, 11, 20))

    def test_cloud_attaches_reports_without_changing_article_counts(self):
        c = newstrend.cloud(date(2026, 12, 1), rfp_counts={})
        by = {r["k"]: r for r in c["terms"]}
        self.assertEqual((by["AI 에이전트"]["cur"], by["RAG"]["cur"]), (2, 2))     # 보고서는 기사 수에 안 들어감
        self.assertEqual((by["AI 에이전트"]["reports"], by["RAG"]["reports"]), (1, 1))   # 지난달 보고서는 빼고, 요약에 나온 것도 셈
        self.assertEqual(by["AI 에이전트"]["report_items"][0]["publisher"], "정보통신기획평가원")
        self.assertEqual((c["org_reports_total"], c["org_reports_matched"]), (3, 2))
        self.assertEqual([r["terms"] for r in c["org_reports"]], [["AI 에이전트"], ["RAG"]])
        self.assertNotIn("_finder", by["RAG"])                                    # JSON 으로 저장할 수 있어야 함
        import json
        json.dumps(c, default=str)

    def test_term_page_and_report_page_show_reports(self):
        from . import report
        from .models import Report
        page = self.client.get(f"/trends/term/{self.t.pk}/").content.decode()
        self.assertIn("행동하는 AI 시대", page)
        self.assertIn("AI 에이전트 지난달 보고서", page)
        self.assertNotIn("물의 소리로", page)
        Report.objects.create(month="2026-12", data=report.build("2026-12"))
        page = self.client.get("/report/", {"month": "2026-12"}).content.decode()
        self.assertIn("용어 관련 유관기관 보고서", page)
        self.assertIn("기관 보고서 1건", page)
        self.assertIn(KPMG[5], page)
