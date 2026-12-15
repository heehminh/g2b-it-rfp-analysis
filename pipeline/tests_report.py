from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from . import report
from .models import Document, Notice, Project, Report, Requirement


def make_project(name, seen, fields=("ERP",), reqs=(), biz="신규 구축", org="A기관", amount=100):
    p = Project.objects.create(key=name, name=name, org=org, first_seen=seen, field=fields[0], fields=list(fields),
                               biz_type=biz, amount=amount, rule_version="0.1")
    if reqs:
        n = Notice.objects.create(source="g2b", notice_no=name, title=name, project=p)
        d = Document.objects.create(notice=n, file_name="rfp.hwp", path="x")
        for i, r in enumerate(reqs):
            Requirement.objects.create(document=d, project=p, seq=i, req_id=f"SFR-{i:03d}", category="기능 요구사항", name=r)
    return p


class ReportTests(TestCase):
    def test_tokens_drop_generic_words_and_josa(self):
        self.assertEqual(report.tokens("AI 챗봇을 통한 시스템 요구사항"), {"AI", "챗봇"})

    def test_month_math(self):
        self.assertEqual(report.add_months(date(2026, 1, 1), -1), date(2025, 12, 1))
        self.assertEqual(report.previous_month(date(2026, 1, 15)), "2025-12")

    def test_keywords_cover_all_fields_not_just_draft_fields(self):
        for i in range(2):
            make_project(f"이전{i}", date(2026, 7, 1 + i), fields=("기타",), reqs=["챗봇 상담"])
        for i in range(2):
            make_project(f"최근{i}", date(2026, 11, 1 + i), fields=("기타",), reqs=["대시보드 조회"])
        d = report.build("2026-11", months=3)
        self.assertEqual(set(d), {"month", "as_of", "scope", "news", "keywords", "keywords_all", "fields"})
        self.assertIn("대시보드", [r["k"] for r in d["keywords"]["new"]])

    def test_examples_carry_definition_org_and_biz(self):
        p = make_project("최근", date(2026, 11, 1), reqs=["대시보드 조회"], org="한국철도공사")
        Requirement.objects.filter(project=p).update(definition="지표를   대시보드로   제공한다")
        make_project("최근2", date(2026, 11, 2), reqs=["대시보드 조회"])   # 키워드는 사업 2개 이상에 있어야 목록에 오름
        make_project("이전", date(2026, 7, 1), reqs=["챗봇 상담"])
        exs = report.build("2026-11", months=3)["keywords"]["new"][0]["examples"]
        e = next(x for x in exs if x["org"] == "한국철도공사")
        self.assertEqual((e["biz"], e["text"]), ("신규 구축", "지표를 대시보드로 제공한다"))

    def test_keyword_new_and_gone(self):
        for i in range(2):  # 이전 3개월: 챗봇 사업 2개
            make_project(f"이전{i}", date(2026, 7, 1 + i), reqs=["전자결재 연동", "챗봇 상담"])
        for i in range(5):  # 최근 3개월: 대시보드 사업 5개
            make_project(f"최근{i}", date(2026, 11, 1 + i), reqs=["전자결재 연동", "대시보드 조회"])
        k = report.build("2026-11", months=3)["keywords"]
        self.assertTrue(k["small"])
        self.assertIn("대시보드", [r["k"] for r in k["new"]])
        self.assertIn("상담", [r["k"] for r in k["gone"]])
        self.assertNotIn("챗봇", [r["k"] for r in k["gone"]])   # 주시 단어는 따로 보여 줌
        self.assertIn("전자결재", [r["k"] for r in k["steady"]])

    def test_watch_terms_come_from_it_glossary(self):
        from .models import HotTerm
        HotTerm.objects.create(name="RAG", articles=5)
        HotTerm.objects.create(name="피지컬 AI", articles=8)
        HotTerm.objects.create(name="AI 에이전트", aliases="에이전트", articles=6)
        HotTerm.objects.create(name="MOU", articles=7, status="ignored")           # 제외한 용어는 안 봄
        make_project("이전", date(2026, 8, 1), reqs=["문서 검색"])
        p = make_project("최근", date(2026, 11, 1), reqs=["지식 검색", "에이전트 업무 자동화"])
        Requirement.objects.filter(project=p, name="지식 검색").update(definition="검색증강생성(RAG)으로 답변한다")
        make_project("최근2", date(2026, 11, 2), reqs=["피지컬AI 로봇 관제 MOU"])
        w = {r["k"]: r for r in report.build("2026-11", months=3)["keywords"]["watch"]}
        self.assertEqual((w["RAG"]["prev"], w["RAG"]["cur"]), (0, 1))              # 정의 문장에서 찾음, 사업 1개여도 보임
        self.assertIn("검색증강생성", w["RAG"]["examples"][0]["text"])
        self.assertEqual(w["피지컬 AI"]["cur"], 1)                                  # 띄어쓰기가 달라도 같은 용어
        self.assertEqual(w["AI 에이전트"]["cur"], 1)                                # 별칭 '에이전트'
        self.assertNotIn("MOU", w)

    def test_watch_falls_back_to_builtin_dictionary_without_hot_terms(self):
        make_project("최근", date(2026, 11, 1), reqs=["생성형 AI 챗봇"])
        w = {r["k"] for r in report.build("2026-11", months=3)["keywords"]["watch"]}
        self.assertTrue({"생성형 AI", "챗봇"} <= w)

    def test_common_words_leave_change_lists(self):
        for i in range(3):
            make_project(f"이전{i}", date(2026, 8, 1 + i), reqs=["분석 화면", "보안 점검"])
            make_project(f"최근{i}", date(2026, 11, 1 + i), reqs=["분석 화면", "추론 서버", "유지보수 이력"])
        k = report.build("2026-11", months=3)["keywords"]
        listed = {r["k"] for g in ("new", "up", "down", "gone") for r in k[g]}
        self.assertNotIn("분석", listed)               # 양쪽 구간 100% → 자동으로 흔한 말
        self.assertNotIn("유지보수", listed)           # 등록부 [common]
        self.assertIn("분석", [r["k"] for r in k["steady"]])
        self.assertIn("추론", listed)

    def test_words_file_parse(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "w.txt"
            f.write_text("\n".join(["[common]", "기술 # 설명", "[watch]", "rag", "[alias]", "인공지능=ai"]), encoding="utf-8")
            w = report.load_words(f)
        self.assertEqual((w["common"], w["watch"], w["alias"]), ({"기술"}, ["RAG"], {"인공지능": "AI"}))
        self.assertEqual(report.load_words(Path("없는파일.txt"))["watch"], [])

    def test_ensure_monthly_makes_once(self):
        self.assertIsNotNone(report.ensure_monthly(date(2026, 12, 2)))
        self.assertIsNone(report.ensure_monthly(date(2026, 12, 3)))
        self.assertTrue(Report.objects.get(month="2026-11").auto)

    def test_ensure_monthly_remakes_report_made_mid_month(self):
        """12월 중간(12/15)에 만든 12월 리포트는 1월 첫 자동 수집 때 다시 만들고, 그다음 날부터는 그대로 둔다"""
        report.generate("2026-12", today=date(2026, 12, 15))
        self.assertIsNotNone(report.ensure_monthly(date(2027, 1, 2)))
        self.assertEqual(Report.objects.get(month="2026-12").data["as_of"], "2027-01-02")
        self.assertIsNone(report.ensure_monthly(date(2027, 1, 3)))


class ReportViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("u", password="pw")

    def test_requires_login(self):
        self.assertEqual(self.client.get(reverse("pipeline:report")).status_code, 302)
        self.assertEqual(self.client.post(reverse("pipeline:report_generate"), {"month": "2026-11"}).status_code, 302)
        self.assertFalse(Report.objects.exists())

    def test_empty_then_generate_and_view(self):
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("pipeline:report")), "아직 만들어진 리포트가 없습니다")
        make_project("가", date(2026, 11, 3))
        r = self.client.post(reverse("pipeline:report_generate"), {"month": "2026-11"}, follow=True)
        self.assertContains(r, "2026-11 요구사항 키워드 변화")
        self.assertEqual(Report.objects.get().generated_by, self.user)

    def test_bad_month_rejected(self):
        self.client.force_login(self.user)
        self.client.post(reverse("pipeline:report_generate"), {"month": "2026-13"})
        self.assertFalse(Report.objects.exists())
        self.assertEqual(self.client.get(reverse("pipeline:report") + "?month=zz").status_code, 200)


class DraftSystemTests(TestCase):
    def test_draft_system_limited_to_three_fields(self):
        from .forms import DraftForm
        base = {"title": "초안", "memo": ""}
        self.assertFalse(DraftForm({**base, "system": "정보계"}).is_valid())
        self.assertFalse(DraftForm({**base, "system": ""}).is_valid())
        for f in ("ERP", "업무포털", "경영지원"):
            self.assertNotIn("system", DraftForm({**base, "system": f}).errors)


class JosaAndMaintenanceTests(TestCase):
    def test_josa_not_stripped_from_nouns_that_merely_end_like_one(self):
        # '기대효과'(…과)를 '기대효'로 자르지 않는다. 어간이 단어로 따로 쓰인 경우에만 조사를 뗀다
        vocab = {"챗봇", "기대효과"}
        self.assertEqual(report.tokens("기대효과", vocab), {"기대효과"})
        self.assertEqual(report.tokens("기대효과를 챗봇은", vocab), {"기대효과", "챗봇"})
        self.assertEqual(report.tokens("모니터링으로", {"모니터링"}), {"모니터링"})   # 두 글자 조사는 늘 뗌

    def test_maintenance_and_staffing_projects_are_left_out_of_trend(self):
        for i in range(2):
            make_project(f"구축이전{i}", date(2026, 7, 1 + i), reqs=["챗봇 상담"])
            make_project(f"구축최근{i}", date(2026, 11, 1 + i), reqs=["대시보드 조회"])
            make_project(f"유지최근{i}", date(2026, 11, 5 + i), reqs=["정기점검 수행"], biz="유지보수·운영")
            make_project(f"인력최근{i}", date(2026, 11, 8 + i), reqs=["투입인력 관리"], biz="인력지원")
        k = report.build("2026-11", months=3)["keywords"]
        self.assertEqual(k["projects"], 2)
        words = [r["k"] for g in ("new", "up", "down", "gone") for r in k[g]]
        self.assertIn("대시보드", words)
        self.assertNotIn("정기점검", words)
        self.assertNotIn("투입인력", words)


class OverviewTests(TestCase):
    def test_overview_values_and_page(self):
        for i in range(3):
            make_project(f"이전{i}", date(2026, 7, 1 + i), reqs=["챗봇 상담", "전자결재 연동"])
        for i in range(4):
            make_project(f"최근{i}", date(2026, 11, 1 + i), reqs=["대시보드 조회", "전자결재 연동"])
        k = report.build("2026-11", months=3)["keywords"]
        o = report.overview(k)
        self.assertEqual((o["projects"], o["projects_pct"]), (4, 33.3))   # 3 → 4개 사업
        self.assertIn("대시보드", [r["k"] for r in o["rising"]])           # 같은 비중이면 이름순
        self.assertEqual(o["rising"][0]["w_cur"], 100)                     # 가장 큰 비중이 막대 100%
        self.assertEqual(report._pct(5, 0), None)
        u = get_user_model().objects.create_user("ov1", password="pw-Test-12345", is_active=True)
        self.client.force_login(u)
        Report.objects.create(month="2026-11", data=report.build("2026-11", months=3))   # 3개월 구간으로 저장
        page = self.client.get(reverse("pipeline:report"), {"month": "2026-11"}).content.decode()
        self.assertIn("다른 기관은 RFP에 이런 걸 넣는다", page)
        self.assertIn("요즘 IT에선 이런 게 뜬다", page)
        self.assertIn("2026년 11월", page)


class FieldMixTests(TestCase):
    def test_field_mix_counts_and_arrows(self):
        for i in range(2):
            make_project(f"이전ERP{i}", date(2026, 7, 1 + i), fields=("ERP",), reqs=["챗봇 상담"])
        for i in range(3):
            make_project(f"최근ERP{i}", date(2026, 11, 1 + i), fields=("ERP",), reqs=["대시보드 조회"])
        make_project("최근포털", date(2026, 11, 9), fields=("업무포털",), reqs=["대시보드 조회"])
        make_project("최근유지", date(2026, 11, 10), fields=("ERP",), reqs=["점검"], biz="유지보수·운영")   # 유지보수는 뺌
        f = {r["field"]: r for r in report.build("2026-11", months=3)["fields"]}
        self.assertEqual((f["ERP"]["cur"], f["ERP"]["prev"], f["ERP"]["diff"], f["ERP"]["share"]), (3, 2, 1, 75))
        self.assertEqual((f["업무포털"]["cur"], f["업무포털"]["draft"]), (1, True))
        o = report.overview(report.build("2026-11", months=3)["keywords"], list(f.values()))
        self.assertTrue(o["donut"].startswith("conic-gradient("))
        self.assertEqual(report.donut_css([]), "")

    def test_one_page_shows_fields_panel(self):
        for i in range(3):
            make_project(f"이전{i}", date(2026, 7, 1 + i), reqs=["챗봇 상담"])
            make_project(f"최근{i}", date(2026, 11, 1 + i), reqs=["대시보드 조회"])
        u = get_user_model().objects.create_user("fm1", password="pw-Test-12345", is_active=True)
        self.client.force_login(u)
        Report.objects.create(month="2026-11", data=report.build("2026-11", months=3))
        page = self.client.get(reverse("pipeline:report"), {"month": "2026-11"}).content.decode()
        self.assertIn("rp-donut", page)
        self.assertIn("초안 작성", page)
