"""동향 리포트 인쇄(유관기관 보고서 전부·읽는 법 주석·용어 부록)와 '이번 주 뜨는 용어'를 리포트로 옮긴 것 (2026-12-17)"""
from datetime import date
from pathlib import Path
from unittest import mock

from django.test import TestCase

from . import newstrend, orgreports, report
from .models import HotTerm, NewsArticle, Report
from .sources import itfind
from .tests import StaffMixin
from .tests_orgreports import KPMG, NOLINK, SPOT, rss


class ReportPrintTests(StaffMixin, TestCase):
    def setUp(self):
        super().setUp()
        HotTerm.objects.create(name="AI 에이전트", status=HotTerm.Status.APPROVED, definition="스스로 일을 처리하는 AI.")
        HotTerm.objects.create(name="RAG")
        for i, (title, day) in enumerate([("AI 에이전트 확산", date(2026, 12, 3)), ("AI 에이전트 보안", date(2026, 12, 4)),
                                          ("RAG 도입", date(2026, 12, 5)), ("RAG 확산", date(2026, 12, 6))]):
            NewsArticle.objects.create(title=title, link=f"https://x/{i}", title_key=f"k{i}", source="A", press="매체", day=day)
        orgreports.save_items(itfind.parse(rss(SPOT, KPMG, NOLINK), "trend"))
        Report.objects.create(month="2026-12", data=report.build("2026-12"))
        Report.objects.create(month="2026-11", data=report.build("2026-11"))
        newstrend.week_forget()
        self.addCleanup(newstrend.week_forget)

    def page(self, month):
        real = newstrend.week
        with mock.patch.object(newstrend, "week", lambda: real(date(2026, 12, 15))):
            return self.client.get("/report/", {"month": month}).content.decode()

    def test_print_parts(self):
        html = self.page("2026-12")
        self.assertIn("부록. 업계 동향 용어", html)
        self.assertIn("스스로 일을 처리하는 AI.", html)                  # 종이에서는 풍선을 못 보므로 부록 표에 설명
        self.assertEqual(html.count('class="rp-printnote print-only"'), 2)   # 1부·2부 끝 읽는 법
        self.assertIn("2부 읽는 법", html.split('class="rp-detail"')[0])   # 인쇄에서 숨기는 2부 상세 영역 밖에 있어야 인쇄됨
        HotTerm.objects.filter(name="RAG").update(definition="리포트를 만든 뒤 붙인 설명.", definition_by="ai")
        self.assertIn("리포트를 만든 뒤 붙인 설명.", self.page("2026-12"))   # 저장된 리포트도 지금 설명으로
        css = (Path(__file__).parent / "static/pipeline/app.css").read_text(encoding="utf-8")
        self.assertIn(".rp-otable.rp-folded .rp-extra { display:table-row; }", css)   # 접어 둔 보고서도 인쇄

    def test_week_box_on_newest_report_only_and_nav_tab_removed(self):
        html = self.page("2026-12")
        self.assertIn("이번 주 뜨는 용어", html)
        self.assertIn('href="/trends/"', html)                            # 리포트 안 링크로만
        self.assertNotIn('aria-current="page">업계 동향 용어', html)
        self.assertNotIn('>업계 동향 용어</a>', html)                       # 메뉴 탭 없음
        self.assertNotIn("이번 주 뜨는 용어", self.page("2026-11"))
        r = self.client.get("/trends/")                                     # 화면은 그대로 열림 (메뉴 위치는 동향 리포트)
        self.assertContains(r, 'aria-current="page">동향 리포트')
