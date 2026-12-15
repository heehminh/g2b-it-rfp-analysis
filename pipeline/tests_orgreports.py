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
        page = self.client.get("/trends/term/", {"term": self.t.name}).content.decode()
        self.assertIn("행동하는 AI 시대", page)
        self.assertIn("AI 에이전트 지난달 보고서", page)
        self.assertNotIn("물의 소리로", page)
        Report.objects.create(month="2026-12", data=report.build("2026-12"))
        page = self.client.get("/report/", {"month": "2026-12"}).content.decode()
        self.assertIn("용어 관련 유관기관 보고서", page)
        self.assertIn("기관 보고서 1건", page)
        self.assertIn(KPMG[5], page)


LIST_HTML = """<table class="BoardList"><tbody>
<tr><th scope="row" data-cell-header="번호"> 2 </th><td data-cell-header="분야">AI</td>
<td data-cell-header="제목"><a href="/trend/relatedOrganDetail.do?id=02-001-250203-000001">AI 컴퓨팅 &amp; 인프라 [디지털 아웃룩]</a></td>
<td data-cell-header="출처">정보통신기획평가원</td><td data-cell-header="발행일">2025-01-31</td></tr>
<tr><th scope="row" data-cell-header="번호"> 1 </th><td data-cell-header="분야">SW</td>
<td data-cell-header="제목"><a href="/trend/relatedOrganDetail.do?id=02-001-250120-000005">RAG 도입 동향</a></td>
<td data-cell-header="출처">NIPA</td><td data-cell-header="발행일">2025-01-20</td></tr>
</tbody></table><a class='BtnLast' href='javascript:void(0);' onclick='goToPage(3);'>다음</a>"""
DETAIL_HTML = """<article id="Cont"><h5>RAG 도입 동향</h5><dl class="filedown"><dt>원문정보 :</dt>
<dd><a href="https://www.itfind.or.kr/admin/getStreamDocsRegi.htm?identifier=02-001-250120-000005" target="_blank">사본 바로가기</a></dd></dl>
<div class="view_cont line-to-br">1. 개요
2. RAG\u200b 사례</div><div class="view_cont"><span class="line-to-br">검색 증강 생성은 …</span></div></article>"""


class WebBackfillTests(TestCase):
    def test_parse_list_and_detail(self):
        rows, last = itfind.parse_list(LIST_HTML, "periodical")
        self.assertEqual(last, 3)
        self.assertEqual([(r["identifier"], r["title"], r["publisher"], r["day"]) for r in rows],
                         [("02-001-250203-000001", "AI 컴퓨팅 & 인프라 [디지털 아웃룩]", "정보통신기획평가원", date(2025, 1, 31)),
                          ("02-001-250120-000005", "RAG 도입 동향", "NIPA", date(2025, 1, 20))])
        self.assertEqual(rows[1]["detail"], "/trend/relatedOrganDetail.do?id=02-001-250120-000005")
        d = itfind.parse_detail(DETAIL_HTML)
        self.assertEqual(d["desc"], "1. 개요 2. RAG 사례 검색 증강 생성은 …")
        self.assertTrue(d["link"].endswith("identifier=02-001-250120-000005"))
        self.assertEqual(itfind.parse_detail('<dl class="filedown"><dd><a href="x?identifier=">s</a></dd></dl>')["link"], "")

    def test_backfill_skips_known_and_keeps_going_by_page(self):
        rows, _ = itfind.parse_list(LIST_HTML, "periodical")
        orgreports.save_items([{**rows[0], "desc": "있음", "link": "l"}])          # 이미 있는 번호: 상세를 받지 않음
        pages = {1: (rows, 2), 2: ([], 2)}
        details = []
        with mock.patch.object(itfind, "list_page", side_effect=lambda p, a, b, i: pages[i]), \
                mock.patch.object(itfind, "detail", side_effect=lambda p: details.append(p) or {"desc": "요약", "link": ""}):
            r = orgreports.backfill(date(2025, 1, 1), date(2025, 1, 31), lists=["trend/relatedOrgan.do"], pause=0)
        self.assertEqual((r["listed"], r["new"], r["requests"], r["stopped"]), (2, 1, 3, False))
        self.assertEqual(details, ["/trend/relatedOrganDetail.do?id=02-001-250120-000005"])
        o = OrgReport.objects.get(identifier="02-001-250120-000005")
        self.assertEqual((o.desc, o.kind, o.link), ("요약", "periodical", "https://www.itfind.or.kr/trend/relatedOrganDetail.do?id=02-001-250120-000005"))

    def test_backfill_stops_after_repeated_failures(self):
        rows, _ = itfind.parse_list(LIST_HTML, "periodical")
        logs = []
        with mock.patch.object(itfind, "list_page", return_value=(rows, 1)), \
                mock.patch.object(itfind, "detail", side_effect=OSError("503")):
            r = orgreports.backfill(date(2025, 1, 1), lists=["trend/relatedOrgan.do"], pause=0, max_fails=2,
                                    log=lambda n, e: logs.append(str(e)))
        self.assertTrue(r["stopped"])
        self.assertEqual(OrgReport.objects.count(), 0)                    # 상세를 못 받은 것은 저장하지 않음 → 다음에 다시
        self.assertIn("잇따라 실패", logs[-1])


class LockRetryTests(TestCase):
    def test_save_waits_when_database_is_locked(self):
        from django.db import OperationalError
        calls = []

        def flaky(items):
            calls.append(1)
            if len(calls) == 1:
                raise OperationalError("database is locked")
            return 1
        with mock.patch.object(orgreports, "save_items", side_effect=flaky):
            self.assertEqual(orgreports._save_retry([{}], wait=0), 1)
        self.assertEqual(len(calls), 2)
        with mock.patch.object(orgreports, "save_items", side_effect=OperationalError("no such table")):
            with self.assertRaises(OperationalError):
                orgreports._save_retry([{}], wait=0)


class ChartsTests(StaffMixin, TestCase):
    def test_charts_from_old_report_json_without_new_fields(self):
        """기관 보고서·기관별 수가 없는 예전 리포트도 그래프 값이 나오고 화면이 열린다"""
        from . import report
        from .models import Report
        old = {"articles": 10, "terms": [
            {"k": "RAG", "cur": 6, "prev": 2, "trend": "up", "per_k": 6.0, "prev_per_k": 2.0, "pk": None, "articles": []},
            {"k": "MCP", "cur": 3, "prev": 0, "trend": "new", "per_k": 3.0, "prev_per_k": 0.0, "pk": None, "articles": []},
            {"k": "ERP", "cur": 2, "prev": 2, "trend": "hold", "pk": None, "articles": []}], "cloud": ["RAG", "MCP", "ERP"]}
        c = newstrend.charts(old)
        self.assertEqual([r["k"] for r in c["top"]], ["RAG", "MCP", "ERP"])
        self.assertEqual(c["top"][0]["w"], 100)
        self.assertEqual([r["k"] for r in c["change"]], ["RAG", "MCP"])        # 비교 보류 용어는 비교 그래프에서 뺌
        self.assertEqual((c["reports"], c["pubs"], c["kpi"]["reports"]), ([], [], None))
        self.assertEqual({m["key"]: m["n"] for m in c["mix"]}, {"up": 1, "new": 1, "hold": 1})
        data = report.build("2026-12")
        data["news"] = old
        Report.objects.create(month="2026-12", data=data)
        r = self.client.get("/report/", {"month": "2026-12"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "지난달과 비교")
        self.assertNotContains(r, "보고서 낸 기관")

    def test_publishers_fold_into_other(self):
        news = {"terms": [], "org_publishers": [[f"기관{i}", 10 - i] for i in range(10)]}
        pubs = newstrend.charts(news)["pubs"]
        self.assertEqual(len(pubs), newstrend.PUB_BARS + 1)
        self.assertEqual((pubs[-1]["k"], pubs[-1]["n"]), ("그 밖", 2 + 1))
