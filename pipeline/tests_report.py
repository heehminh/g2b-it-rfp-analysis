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
        self.assertEqual(set(d), {"month", "as_of", "scope", "news", "keywords", "keywords_all", "by_biz", "sectors", "bundles", "budget", "policy", "prespec"})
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
        self.assertNotIn("챗봇", [r["k"] for r in k["gone"]])   # 업계 동향 용어는 따로 보여 줌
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

    def test_refresh_current_month_daily_without_ai(self):
        """T-6: 이번 달 리포트가 있을 때만 매일 다시 셈(하루 한 번), AI 해설은 빠짐. 없으면 만들지 않음"""
        self.assertIsNone(report.refresh_current(date(2026, 12, 16)))
        self.assertFalse(Report.objects.exists())
        obj = report.generate("2026-12", today=date(2026, 12, 15))
        obj.data = {**obj.data, "ai": {"summary": ["옛 해설"]}}
        obj.save()
        self.assertIsNone(report.refresh_current(date(2026, 12, 15)))           # 오늘 이미 만든 것
        got = report.refresh_current(date(2026, 12, 16))
        self.assertEqual((got.data["as_of"], "ai" in got.data, got.auto), ("2026-12-16", False, True))
        self.assertIsNone(report.refresh_current(date(2026, 12, 16)))
        self.assertIsNone(report.refresh_current(date(2027, 1, 2)))             # 1월 리포트는 없음 (12월은 ensure_monthly 가)


class PrespecTests(TestCase):
    """T-5 본공고 전 사업: 그 달 사전규격이 나왔고 기준일까지 입찰공고가 없는 신규 구축·고도화 사업"""
    def _project(self, name, pre, bid=None, biz="신규 구축", amount=100_000_000, reqs=()):
        p = make_project(name, pre, biz=biz, amount=amount, reqs=reqs)
        Notice.objects.create(source="g2b_prespec", notice_no="R" + name, title=name, project=p, posted=pre)
        if bid:
            Notice.objects.create(source="g2b_bid", notice_no="B" + name, title=name, project=p, posted=bid)
        return p

    def test_waiting_projects_terms_and_page(self):
        from .models import HotTerm
        HotTerm.objects.create(name="RAG", aliases="RAG", status=HotTerm.Status.APPROVED)
        HotTerm.objects.create(name="잡음말", aliases="잡음말", status=HotTerm.Status.AUTO)
        self._project("AI 상담 RAG 구축", date(2026, 12, 3), amount=900_000_000, reqs=["잡음말 연계"])
        self._project("민원 포털 고도화", date(2026, 12, 10), biz="고도화", reqs=["RAG 기반 검색"])
        self._project("입찰 나온 사업", date(2026, 12, 2), bid=date(2026, 12, 9))
        self._project("입찰 늦게 나온 사업", date(2026, 12, 2), bid=date(2026, 12, 20))   # 기준일 뒤 입찰 → 아직 본공고 전
        self._project("서버 유지관리", date(2026, 12, 4), biz="유지보수·운영")
        self._project("지난달 사전규격", date(2026, 11, 28))
        self._project("기준일 뒤 사전규격", date(2026, 12, 16))
        ps = report.prespec(date(2026, 12, 1), date(2026, 12, 15))
        self.assertEqual(ps["as_of"], "2026-12-15")
        self.assertEqual([r["name"] for r in ps["rows"]], ["AI 상담 RAG 구축", "입찰 늦게 나온 사업", "민원 포털 고도화"])  # 금액 큰 순, 같으면 사전규격 이른 순
        self.assertEqual((ps["n"], ps["with_req"]), (3, 2))
        self.assertEqual(ps["rows"][0]["terms"], ["RAG", "잡음말"])                       # 사업명·요구사항 모두
        self.assertEqual({t["k"]: t["n"] for t in ps["terms"]}, {"RAG": 2, "잡음말": 1})
        self.assertEqual(report.prespec(date(2026, 11, 1))["as_of"], "2026-11-30")       # 지난 달은 말일 기준
        obj = Report.objects.create(month="2026-12", data={**report.build("2026-12", months=3, today=date(2026, 12, 15))})
        self.assertEqual(obj.data["prespec"]["n"], 3)
        HotTerm.objects.filter(name="잡음말").update(status=HotTerm.Status.IGNORED)    # 만든 뒤 '제외'한 용어는 화면에서 빠짐
        self.client.force_login(get_user_model().objects.create_user("ps", password="pw"))
        page = self.client.get(reverse("pipeline:report"), {"month": "2026-12"}).content.decode()
        self.assertIn("본공고 전 사업", page)
        self.assertIn("AI 상담 RAG 구축", page)
        self.assertIn("9억", page)
        self.assertIn('<small class="muted">RAG</small>', page)                         # 사업 줄 용어에서 '잡음말' 빠짐
        self.assertNotIn("잡음말</a>", page)                                              # 용어 목록에서도
        d = obj.data
        d.pop("prespec")                                                                 # 예전 리포트: 칸을 숨김
        Report.objects.filter(pk=obj.pk).update(data=d)
        self.assertNotIn("본공고 전 사업", self.client.get(reverse("pipeline:report"), {"month": "2026-12"}).content.decode())

    def test_prespec_only_command_keeps_other_parts(self):
        import io
        from django.core.management import call_command
        self._project("AI 상담 구축", date(2026, 11, 20))
        obj = report.generate("2026-11", today=date(2026, 12, 3))
        d = obj.data
        d.pop("prespec")
        d["ai"] = {"summary": ["남겨 둘 해설"]}
        Report.objects.filter(pk=obj.pk).update(data=d)
        out = io.StringIO()
        call_command("make_report", month="2026-11", prespec_only=True, stdout=out)
        self.assertIn("본공고 전 사업: 1개 (2026-11-30 기준", out.getvalue())
        self.assertEqual(Report.objects.get(pk=obj.pk).data["ai"], {"summary": ["남겨 둘 해설"]})


class ReportViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("u", password="pw")

    def test_report_made_mid_month_is_marked_in_progress(self):
        """T-6: 그 달이 끝나기 전에 만든 리포트는 '진행 중 · ○월 ○일까지 자료' (인쇄에도 나옴). 달이 끝난 뒤 만든 것은 표시 없음"""
        report.generate("2026-12", today=date(2026, 12, 15))
        report.generate("2026-11", today=date(2026, 12, 2))
        self.client.force_login(self.user)
        url = reverse("pipeline:report")
        page = self.client.get(url, {"month": "2026-12"}).content.decode()
        self.assertIn("진행 중 · 12월 15일까지 자료", page)
        self.assertIn('2026-12 (진행 중)</option>', page)
        self.assertIn('>2026-11</option>', page)
        self.assertNotIn("진행 중 ·", self.client.get(url, {"month": "2026-11"}).content.decode())
        d = Report.objects.get(month="2026-12").data                            # as_of 없는 예전 리포트는 생성 시각으로
        d.pop("as_of")
        from datetime import datetime, timezone as tz
        Report.objects.filter(month="2026-12").update(data=d, generated=datetime(2026, 12, 10, 1, tzinfo=tz.utc))
        self.assertIn("진행 중 · 12월 10일까지 자료", self.client.get(url, {"month": "2026-12"}).content.decode())
        self.assertEqual(report.in_progress_months(), {"2026-12"})
        Report.objects.filter(month="2026-12").update(generated=datetime(2027, 1, 2, 1, tzinfo=tz.utc))
        self.assertNotIn("진행 중 ·", self.client.get(url, {"month": "2026-12"}).content.decode())
        self.assertEqual(report.in_progress_months(), set())

    def test_requires_login(self):
        self.assertEqual(self.client.get(reverse("pipeline:report")).status_code, 302)
        self.assertEqual(self.client.post(reverse("pipeline:report_generate"), {"month": "2026-11"}).status_code, 302)
        self.assertFalse(Report.objects.exists())

    def test_empty_then_generate_and_view(self):
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("pipeline:report")), "생성된 리포트 없음")
        make_project("가", date(2026, 11, 3))
        r = self.client.post(reverse("pipeline:report_generate"), {"month": "2026-11"}, follow=True)
        self.assertContains(r, "2부 자세히 보기")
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
        self.assertIn("타 기관 제안요청서 요구사항 동향", page)
        self.assertIn("IT 산업 동향 키워드", page)
        self.assertIn("2026년 11월", page)


class SectorTests(TestCase):
    """리포트 분야(classify.sectors): 분야 > 사업유형, 교육·학사·공간정보·안전·재난은 2부에서 뺌"""

    def test_sector_priority(self):
        from .classify.sectors import classify_sector
        cases = {
            "JST공유대학 AI-LXP 기반 학습관리시스템(LMS) 고도화": "AI·데이터",     # AI 가 들면 교육 사업이라도 AI·데이터
            "대학정보화시스템(U-ERP) 고도화 사업": "행정·경영지원",                  # ERP 가 학교 이름보다 먼저
            "한영대학교 교직원 포털 및 급여관리 시스템 구축": "행정·경영지원",
            "[글로컬대학사업]경북대학교 학사정보시스템 기반 구축 사업": "교육·학사",
            "2026년 하수사업 GIS DB 구축용역": "공간정보",
            "재난예경보시설 신규설치 및 통합플랫폼 구축사업": "안전·재난",
            "TS 정보시스템 재해 복구 환경 구축 용역": "인프라·보안",                # 재해복구(DR)는 인프라
            "천안시 초정밀 버스정보시스템(BIS) 구축사업": "교통·물류",
            "전남광주통합특별시 대표 누리집 구축": "홈페이지·대국민 서비스",
            "EMR 통합의료정보시스템 개발": "기타",
        }
        self.assertEqual({t: classify_sector(t) for t in cases}, cases)
        org_cases = {   # 사업명에 신호가 없으면 발주기관이 교육청·대학교일 때 교육·학사 (산학협력단·병원은 아님)
            ("차세대 통합정보시스템 구축", "원광대학교"): "교육·학사",
            ("2026년 꿈it(잇)다 시스템 고도화", "경기도교육청"): "교육·학사",
            ("스마트 지역 창업 시스템 구축", "서원대학교 산학협력단"): "기타",
            ("대학정보화시스템(U-ERP) 고도화", "A대학교"): "행정·경영지원",
            ("외부망 VDI 고도화 구축", ""): "인프라·보안",
            ("광역정보시스템 환승손실분담금 산출기능 개발", ""): "교통·물류",
            ("울산과학기술원 차세대 포탈시스템 구축", ""): "행정·경영지원",
        }
        self.assertEqual({k: classify_sector(*k) for k in org_cases}, org_cases)

    def test_sectors_with_biz_types_and_excluded_fields(self):
        for i in range(2):
            make_project(f"이전 ERP 구축{i}", date(2026, 7, 1 + i), reqs=["챗봇 상담"])
        for i in range(3):
            make_project(f"최근 ERP 구축{i}", date(2026, 11, 1 + i), reqs=["대시보드 조회"])
        make_project("최근 ERP 고도화", date(2026, 11, 8), reqs=["대시보드 조회"], biz="고도화")
        make_project("최근 홈페이지 개편", date(2026, 11, 9), reqs=["대시보드 조회"])
        make_project("최근 ERP 유지", date(2026, 11, 10), reqs=["점검"], biz="유지보수·운영")      # 유지보수는 뺌
        make_project("최근 학사정보시스템 구축", date(2026, 11, 11), reqs=["대시보드 조회"])      # 교육·학사는 뺌
        make_project("최근 GIS DB 구축", date(2026, 11, 12), reqs=["대시보드 조회"])           # 공간정보는 뺌
        d = report.build("2026-11", months=3)
        self.assertEqual(d["keywords"]["projects"], 5)                       # 키워드 비교도 같은 사업만
        s = {r["sector"]: r for r in d["sectors"]}
        self.assertEqual(set(s), {"행정·경영지원", "홈페이지·대국민 서비스"})
        erp = s["행정·경영지원"]
        self.assertEqual((erp["cur"], erp["prev"], erp["diff"], erp["share"]), (4, 2, 2, 80))
        self.assertEqual(erp["biz"], [{"biz": "신규 구축", "n": 3}, {"biz": "고도화", "n": 1}])
        self.assertEqual(sum(r["cur"] for r in d["sectors"]), d["keywords"]["projects"])
        o = report.overview(d["keywords"], None, d["sectors"])
        bar = next(r for r in o["sectors"] if r["sector"] == "행정·경영지원")
        self.assertEqual((bar["w"], [b["w"] for b in bar["biz"]]), (100, [75.0, 25.0]))
        self.assertEqual([b["biz"] for b in o["biz_legend"]], ["신규 구축", "고도화"])

    def _page(self, data):
        u = get_user_model().objects.create_user("fm1", password="pw-Test-12345", is_active=True)
        self.client.force_login(u)
        Report.objects.create(month="2026-11", data=data)
        return self.client.get(reverse("pipeline:report"), {"month": "2026-11"}).content.decode()

    def test_page_shows_sector_bars(self):
        for i in range(3):
            make_project(f"이전 ERP{i}", date(2026, 7, 1 + i), reqs=["챗봇 상담"])
            make_project(f"최근 ERP{i}", date(2026, 11, 1 + i), reqs=["대시보드 조회"])
        page = self._page(report.build("2026-11", months=3))
        self.assertIn("rp-sectors", page)
        self.assertIn("분야별 사업 · 사업유형", page)
        self.assertNotIn("rp-donut", page)
        self.assertIn('href="/report/sector?month=2026-11&amp;name=%ED%96%89%EC%A0%95%C2%B7%EA%B2%BD%EC%98%81%EC%A7%80%EC%9B%90"', page)

    def test_sector_page_lists_projects_by_biz_and_period(self):
        for i in range(3):
            make_project(f"이전 ERP{i}", date(2026, 7, 1 + i), reqs=["챗봇 상담"])
        make_project("최근 ERP 구축", date(2026, 11, 1), reqs=["대시보드 조회"])
        make_project("최근 ERP 고도화", date(2026, 11, 2), reqs=["대시보드 조회", "로그인"], biz="고도화")
        make_project("최근 홈페이지 개편", date(2026, 11, 3), reqs=["대시보드 조회"])
        make_project("최근 학사정보시스템 구축", date(2026, 11, 4), reqs=["대시보드 조회"])   # 뺀 분야
        self._page(report.build("2026-11", months=3))
        url = "/report/sector"
        page = self.client.get(url, {"month": "2026-11", "name": "행정·경영지원"}).content.decode()
        self.assertIn("최근 ERP 구축", page)
        self.assertIn("최근 ERP 고도화", page)
        self.assertNotIn("홈페이지 개편", page)
        self.assertNotIn("이전 ERP0", page)
        page = self.client.get(url, {"month": "2026-11", "name": "행정·경영지원", "biz": "고도화"}).content.decode()
        self.assertIn("최근 ERP 고도화", page)
        self.assertNotIn("최근 ERP 구축<", page)
        page = self.client.get(url, {"month": "2026-11", "name": "행정·경영지원", "period": "prev"}).content.decode()
        self.assertIn("이전 ERP0", page)
        self.assertEqual(self.client.get(url, {"month": "2026-11", "name": "교육·학사"}).status_code, 404)   # 뺀 분야는 없음
        self.assertEqual(self.client.get(url, {"month": "2026-10", "name": "기타"}).status_code, 404)        # 없는 리포트

    def test_old_report_with_fields_still_shows_donut(self):
        """예전에 저장한 리포트(AI 해설이 붙어 다시 만들기 어려운 것)는 fields(초안 분야 도넛)로 그대로 보임"""
        for i in range(3):
            make_project(f"이전{i}", date(2026, 7, 1 + i), reqs=["챗봇 상담"])
            make_project(f"최근{i}", date(2026, 11, 1 + i), reqs=["대시보드 조회"])
        d = report.build("2026-11", months=3)
        d.pop("sectors")
        d["fields"] = report.field_mix(date(2026, 11, 1), 3)
        page = self._page(d)
        self.assertIn("rp-donut", page)
        self.assertIn("초안 작성", page)
        self.assertNotIn("rp-sectors", page)
        self.assertEqual(report.donut_css([]), "")


class BizSplitTests(TestCase):
    """T-8: 2부 키워드 비교는 신규 구축·고도화만, ISP·컨설팅과 감리는 따로 (섞이면 '감리·목표'가 늘어 보임)"""

    def test_isp_and_audit_kept_out_of_main_comparison(self):
        for i in range(2):
            make_project(f"이전{i}", date(2026, 7, 1 + i), reqs=["챗봇 상담"])
            make_project(f"최근{i}", date(2026, 11, 1 + i), reqs=["대시보드 조회"])
            make_project(f"최근 감리{i}", date(2026, 11, 3 + i), reqs=["감리 대응"], biz="감리")
            make_project(f"최근 ISP{i}", date(2026, 11, 5 + i), reqs=["목표모델 설계"], biz="ISP·컨설팅")
        d = report.build("2026-11", months=3)
        k = d["keywords"]
        self.assertEqual((k["projects"], k["biz"]), (2, ["신규 구축", "고도화"]))
        self.assertNotIn("감리", [r["k"] for r in k["new"]])
        self.assertNotIn("감리", [r["k"] for r in d["keywords_all"]["new"]])
        self.assertEqual(d["by_biz"]["감리"]["projects"], 2)
        self.assertIn("감리", [r["k"] for r in d["by_biz"]["감리"]["new"] + d["by_biz"]["감리"]["steady"]])
        self.assertEqual(sum(r["cur"] for r in d["sectors"]), 6)   # 분야 막대는 모든 사업유형
        u = get_user_model().objects.create_user("bz1", password="pw-Test-12345", is_active=True)
        self.client.force_login(u)
        Report.objects.create(month="2026-11", data=d)
        page = self.client.get(reverse("pipeline:report"), {"month": "2026-11"}).content.decode()
        self.assertIn("감리 사업", page)
        self.assertIn("ISP·컨설팅 사업", page)
        self.assertIn("신규 구축·고도화 사업 제안요청서", page)

    def test_old_report_without_by_biz_still_shows(self):
        make_project("이전", date(2026, 7, 1), reqs=["챗봇 상담"])
        for i in range(2):
            make_project(f"최근{i}", date(2026, 11, 1 + i), reqs=["대시보드 조회"])
        d = report.build("2026-11", months=3)
        d.pop("by_biz")
        for key in ("keywords", "keywords_all"):
            d[key].pop("biz")
        u = get_user_model().objects.create_user("bz2", password="pw-Test-12345", is_active=True)
        self.client.force_login(u)
        Report.objects.create(month="2026-11", data=d)
        page = self.client.get(reverse("pipeline:report"), {"month": "2026-11"}).content.decode()
        self.assertIn("구축·고도화 사업 제안요청서의 기능 요구사항", page)
        self.assertNotIn("감리 사업", page)


class QuadrantTests(TestCase):
    """T-9: 1부 보도량 × 제안요청서 반영 2×2"""

    def test_quadrant_cells(self):
        from . import newstrend
        rows = [{"k": "A", "cur": 100, "rfp": 300}, {"k": "B", "cur": 90, "rfp": 5}, {"k": "C", "cur": 10, "rfp": 200},
                {"k": "D", "cur": 5, "rfp": 3}, {"k": "E", "cur": 80, "rfp": 0}]
        q = newstrend.quadrant(rows)
        self.assertEqual(q["mid"], 80)
        self.assertEqual([[r["k"] for r in q[c]] for c in ("main", "early", "settled", "watch", "none")],
                         [["A"], ["B"], ["C"], ["D"], ["E"]])   # RFP 0건은 '검토 후보'에 넣지 않음
        self.assertEqual(newstrend.quadrant([{"k": "A", "cur": 3}]), {})   # rfp 없는 옛 자료는 그리지 않음
        self.assertEqual(newstrend.charts({"terms": rows})["quad"]["early"][0]["k"], "B")


class BudgetTests(TestCase):
    """T-10: 분야·사업유형별 사업 금액(중앙값·사분위)과 기술:가격 평가 비율·계약방법"""

    def _bid(self, p, tech, price, method, posted):
        Notice.objects.create(source="g2b_bid", notice_no=f"{p.name}-{posted}", title=p.name, project=p, posted=posted,
                              tech_ratio=tech, price_ratio=price, contract_method=method)

    def test_budget_mix(self):
        for i, amt in enumerate([100_000_000, 200_000_000, 300_000_000, 1]):   # 1원은 잘못 적은 값 → 금액 통계에서 뺌
            p = make_project(f"최근 ERP 구축{i}", date(2026, 11, 1 + i), amount=amt)
            self._bid(p, "80", "20", "일반경쟁", date(2026, 10, 1))          # 옛 공고
            self._bid(p, "90" if i else "", "10" if i else "", "제한경쟁", date(2026, 11, 1))   # 새 공고 (첫 사업은 비율 없음 → 옛 값)
        make_project("최근 ERP 유지보수", date(2026, 11, 9), biz="유지보수·운영", amount=900_000_000)   # 동향 범위 밖
        make_project("최근 학사정보시스템 구축", date(2026, 11, 9), amount=900_000_000)                  # 뺀 분야
        make_project("이전 ERP 구축", date(2026, 7, 1), amount=50_000_000)
        b = report.budget_mix(date(2026, 11, 1), 3)
        r = next(x for x in b["biz"] if x["biz"] == "신규 구축")
        self.assertEqual((r["n"], r["n_amt"], r["med"], r["prev_med"]), (4, 3, 200_000_000, 50_000_000))
        self.assertEqual((r["ratio"], r["ratio_n"], r["method"]), ({"90:10": 3, "80:20": 1}, 4, {"제한경쟁": 4}))
        self.assertEqual(b["total"]["n"], 4)
        self.assertEqual([s["sector"] for s in b["sectors"]], ["행정·경영지원"])
        v = report.budget_view(b)
        self.assertEqual((v["rows"][0]["med_s"], v["rows"][0]["diff"], v["rows"][0]["ratio_bars"][0]["w"]), ("2억", 300, 75.0))
        self.assertEqual((report.won(45_000_000), report.won(1_250_000_000), report.won(None)), ("4,500만", "12.5억", "-"))

    def test_page_shows_budget_and_old_report_without_it(self):
        for i in range(2):
            make_project(f"이전 ERP{i}", date(2026, 7, 1 + i), reqs=["챗봇 상담"], amount=80_000_000)
            make_project(f"최근 ERP{i}", date(2026, 11, 1 + i), reqs=["대시보드 조회"], amount=120_000_000)
        d = report.build("2026-11", months=3)
        u = get_user_model().objects.create_user("bd1", password="pw-Test-12345", is_active=True)
        self.client.force_login(u)
        Report.objects.create(month="2026-11", data=d)
        page = self.client.get(reverse("pipeline:report"), {"month": "2026-11"}).content.decode()
        self.assertIn("사업유형별 사업 금액", page)
        self.assertIn("1.2억", page)
        d.pop("budget")
        Report.objects.filter(month="2026-11").update(data=d)
        page = self.client.get(reverse("pipeline:report"), {"month": "2026-11"}).content.decode()
        self.assertNotIn("사업유형별 사업 금액", page)


class BundleTests(TestCase):
    """T-11: 요구사항 이름을 묶어 분류(기능·보안 …)마다 많이 넣는·늘어난 묶음. 비중은 기관 기준"""

    def _ser(self, p, name, detail=""):
        d = Document.objects.filter(notice__project=p).first()
        Requirement.objects.create(document=d, project=p, seq=99, req_id="SER-001", category="보안 요구사항", name=name, detail=detail)

    def _data(self):
        for i in range(5):
            make_project(f"이전{i}", date(2026, 7, 1 + i), reqs=["대시보드 조회", "기타"], org=f"이전기관{i}")
        for i in range(5):
            p = make_project(f"최근{i}", date(2026, 11, 1 + i), reqs=["대시보드 조회", "기타"], org=f"최근기관{i}")
            self._ser(p, "시큐어 코딩 적용" if i % 2 else "시큐어코딩 적용", detail="행정안전부 SW 개발보안 가이드 준수")
        p = Project.objects.get(name="최근0")
        Requirement.objects.create(document=Document.objects.filter(notice__project=p).first(), project=p, seq=50,
                                   req_id="SFR-050", category="기능 요구사항", name="대시보드 조회")   # 같은 사업 두 번 → 한 번

    def test_bundles_by_category(self):
        self._data()
        b = report.bundles(date(2026, 11, 1), 3)
        self.assertEqual((b["orgs"], b["prev_orgs"]), (5, 5))
        groups = {g["cat"]: g for g in b["groups"]}
        sec = groups["SER"]["rising"][0]
        self.assertEqual((sec["orgs"], sec["prev_orgs"], sec["share_cur"]), (5, 0, 100.0))
        self.assertIn(sec["k"], ("시큐어 코딩 적용", "시큐어코딩 적용"))
        self.assertEqual(len(sec["examples"]), 3)
        self.assertEqual(sec["examples"][0]["text"], "행정안전부 SW 개발보안 가이드 준수")
        dash = groups["SFR"]["common"][0]
        self.assertEqual((dash["k"], dash["orgs"], dash["prev_orgs"]), ("대시보드 조회", 5, 5))
        self.assertEqual(groups["SFR"]["rising"], [])   # 같은 비율은 늘어난 것이 아님
        self.assertNotIn("기타", [x["k"] for g in b["groups"] for x in g["common"]])   # 내용 없는 이름은 뺌
        v = report.bundle_view(b)
        self.assertEqual((v["rows"][0]["label"], v["n_nonfunc"]), ("보안", 1))

    def test_bullets_are_cleaned_from_examples(self):
        self.assertEqual(report.clean_bullets("ㅇ 주요 서비스는 최소 200명 이상 지원 ㅇ 백업은 매일"),
                         "주요 서비스는 최소 200명 이상 지원 · 백업은 매일")
        self.assertEqual(report.clean_bullets("○ - 이중화 구성"), "이중화 구성")
        self.assertEqual(report.clean_bullets("ㅇㅇ기관 연계"), "ㅇㅇ기관 연계")   # 글머리가 아닌 'ㅇ' 은 그대로

    def test_short_names_need_the_same_core_word(self):
        from pipeline import gaps
        near = lambda a, b: report._near(gaps.normalize(a), gaps.normalize(b))
        self.assertTrue(near("근태관리", "종합근태관리 – 기본"))
        self.assertTrue(near("자금관리", "자금집행관리"))
        self.assertTrue(near("시큐어 코딩 적용", "시큐어코딩 적용"))
        self.assertFalse(near("근태관리", "로그 수집 및 수집상태 관리"))   # '태관'·'관리'만 겹침 (유사도 0.6)
        self.assertFalse(near("세무관리", "임직원 업무 관리"))
        self.assertFalse(near("자금관리", "퇴직금관리"))
        self.assertFalse(near("시스템 통계", "시스템 통합 방안"))

    def _sector_data(self):
        """AI 사업은 두 구간 모두 대시보드, ERP 사업은 최근에만 근태 관리 (직전엔 대시보드)"""
        for i in range(5):
            make_project(f"AI 챗봇 구축 이전{i}", date(2026, 7, 1 + i), reqs=["대시보드 조회"], org=f"AI이전{i}")
            make_project(f"통합 ERP 구축 이전{i}", date(2026, 7, 10 + i), reqs=["대시보드 조회"], org=f"ERP이전{i}")
            make_project(f"AI 챗봇 구축 최근{i}", date(2026, 11, 1 + i), reqs=["대시보드 조회"], org=f"AI최근{i}")
            make_project(f"통합 ERP 구축 최근{i}", date(2026, 11, 10 + i), reqs=["근태 관리"], org=f"ERP최근{i}")

    def test_bundles_by_sector_and_skew_tag(self):
        self._sector_data()
        b = report.bundles(date(2026, 11, 1), 3)
        sfr = {g["cat"]: g for g in b["groups"]}["SFR"]
        kt = next(x for x in sfr["rising"] if x["k"] == "근태 관리")
        self.assertEqual(kt["sector"], "행정·경영지원")             # 넣은 기관 5곳이 모두 ERP 분야 (기본 몫 50%의 2배)
        dash = next(x for x in sfr["common"] if x["k"] == "대시보드 조회")
        self.assertEqual(dash["sector"], "AI·데이터")              # 최근엔 AI 사업만 넣음
        erp = b["by_sector"]["행정·경영지원"]
        self.assertEqual((erp["orgs"], erp["prev_orgs"], erp["small"]), (5, 5, True))
        self.assertEqual([(x["k"], x["share_prev"], x["share_cur"], x["label"]) for x in erp["rising"]], [("근태 관리", 0.0, 100.0, "기능")])
        self.assertEqual([x["k"] for x in erp["falling"]], ["대시보드 조회"])
        self.assertTrue(all("ERP" in e["project"] for e in erp["rising"][0]["examples"]))
        ai = b["by_sector"]["AI·데이터"]
        self.assertEqual(([x["k"] for x in ai["common"]], ai["rising"]), (["대시보드 조회"], []))   # 분야 안에선 그대로
        v = report.bundle_view(b)
        self.assertEqual(next(r for r in v["rows"] if r["k"] == "근태 관리")["sector"], "행정·경영지원")

    def test_sector_page_shows_its_bundles(self):
        self._sector_data()
        Report.objects.create(month="2026-11", data=report.build("2026-11", months=3))
        self.client.force_login(get_user_model().objects.create_user("bs1", password="pw-Test-12345", is_active=True))
        page = self.client.get(reverse("pipeline:report"), {"month": "2026-11"}).content.decode()
        self.assertIn("행정·경영지원 위주", page)
        self.assertIn("분야별 요구사항 묶음", page)
        page = self.client.get(reverse("pipeline:report_sector"), {"month": "2026-11", "name": "행정·경영지원"}).content.decode()
        self.assertIn("행정·경영지원 분야 요구사항 묶음", page)
        self.assertIn("근태 관리", page)
        self.assertIn("추세 참고용", page)
        d = Report.objects.get(month="2026-11").data
        d["bundles"].pop("by_sector")      # 분야별 계산 전에 만든 리포트
        Report.objects.filter(month="2026-11").update(data=d)
        r = self.client.get(reverse("pipeline:report_sector"), {"month": "2026-11", "name": "행정·경영지원"})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("분야 요구사항 묶음 <small", r.content.decode())

    def test_page_shows_bundles(self):
        self._data()
        d = report.build("2026-11", months=3)
        u = get_user_model().objects.create_user("bn1", password="pw-Test-12345", is_active=True)
        self.client.force_login(u)
        Report.objects.create(month="2026-11", data=d)
        page = self.client.get(reverse("pipeline:report"), {"month": "2026-11"}).content.decode()
        self.assertIn("요구사항 묶음 비중 변화", page)   # 2026-12-18 부터 낱말 키워드 그림 대신
        self.assertIn("늘어난 요구사항 묶음", page)
        self.assertIn("많이 넣는 기능 요구사항", page)
        self.assertNotIn("주요 요구사항 키워드", page)
        self.assertNotIn("키워드 비중 변화", page)
        self.assertIn("rp-bundles", page)
        self.assertIn("행정안전부 SW 개발보안 가이드 준수", page)
        d.pop("bundles")
        Report.objects.filter(month="2026-11").update(data=d)
        page = self.client.get(reverse("pipeline:report"), {"month": "2026-11"}).content.decode()
        self.assertNotIn("늘어난 요구사항 묶음", page)
        self.assertIn("키워드 비중 변화", page)   # 묶음이 없는 예전 리포트는 낱말 그림
