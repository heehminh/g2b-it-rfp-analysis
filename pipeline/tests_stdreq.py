"""표준 요구사항 사전 (stdreq): 세부내용을 항목으로 나누기, 여러 기관에 공통인 항목 고르기, 사전 만들기 명령"""
from io import StringIO

from django.core.cache import cache
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from . import stdreq
from .models import Document, Notice, Project, Requirement, Source, StdRequirement


class SplitItemsTests(SimpleTestCase):
    def test_inline_bullets_levels_and_table(self):
        got = stdreq.split_items("· 본예산 신청 - 예산 리스트를 조회하여야 함 - 신청정보를 입력하는 기능 │ 산출 정보 │ 화면설계서\n"
                                 "○ 예산조정 ∘ 추경예산 설정 ③ 장애이력 관리")
        self.assertEqual(got, [("본예산 신청", 0), ("예산 리스트를 조회하여야 함", 1), ("신청정보를 입력하는 기능", 1),
                               ("예산조정", 0), ("추경예산 설정", 1), ("장애이력 관리", 0)])

    def test_hyphen_inside_word_kept_and_short_dropped(self):
        self.assertEqual(stdreq.split_items("e-러닝 콘텐츠 관리 기능\n- 등"), [("e-러닝 콘텐츠 관리 기능", 0)])


class BuildEntryTests(TestCase):
    def mk(self, name, org, detail, req_name="예산편성 관리", output="화면설계서, 프로그램 목록"):
        p = Project.objects.create(key=name, name=name, demand_org=org, fields=["ERP"], field="ERP", biz_type="고도화")
        n = Notice.objects.create(source=Source.MANUAL, notice_no=name, title=name, project=p)
        d = Document.objects.create(notice=n, file_name="r.hwp", kind=Document.Kind.RFP)
        return Requirement.objects.create(document=d, project=p, seq=1, req_id="SFR-001", category="기능 요구사항",
                                          name=req_name, definition="예산의 편성 및 관리 기능", detail=detail, output=output)

    def setUp(self):
        cache.clear()
        common = "○ 부서별 예산 요구 입력 및 취합 기능\n○ 편성 단계별 조정 이력 관리 기능\n"
        self.reqs = [
            self.mk("A", "가기관", common + "○ 추경 예산 편성 기능\n○ 응답 시간 3초 이내로 조회"),
            self.mk("B", "나기관", common + "○ 추경 예산 편성 기능\n○ 응답 시간 5초 이내로 조회"),
            self.mk("C", "다기관", common + "○ 가기관 전용 예산 연계 기능"),
            self.mk("D", "라기관", "○ 부서별 예산 요구 입력 및 취합 기능\n○ 라기관 고유 기능 3) 그룹웨어 기능"),
            # 같은 기관의 다른 사업: 기관 수로는 한 번만
            self.mk("A2", "가기관", "○ 추경 예산 편성 기능"),
        ]

    def entry(self, **kw):
        return stdreq.build_entry([r.pk for r in self.reqs], ["가기관", "나기관", "다기관", "라기관"], **kw)

    def test_common_and_optional_by_org_share(self):
        e = self.entry()
        self.assertEqual((e["n_projects"], e["n_orgs"], e["n_with_detail"]), (5, 4, 4))
        items = {x["text"]: x for x in e["items"]}
        self.assertTrue(items["부서별 예산 요구 입력 및 취합 기능"]["common"])        # 4/4
        self.assertEqual(items["부서별 예산 요구 입력 및 취합 기능"]["n"], 4)
        self.assertTrue(items["편성 단계별 조정 이력 관리 기능"]["common"])          # 3/4
        self.assertEqual(items["추경 예산 편성 기능"]["n"], 2)                        # 가기관 두 사업은 한 번
        self.assertTrue(items["추경 예산 편성 기능"]["common"])                        # 2/4 = 0.5 (경계는 공통)
        self.assertNotIn("라기관 고유 기능 3) 그룹웨어 기능", items)                  # 한 곳뿐 (찌꺼기)
        self.assertEqual(e["definition"], "예산의 편성 및 관리 기능")
        self.assertEqual(e["outputs"], ["프로그램 목록", "화면설계서"])

    def test_numbers_differ_become_slot(self):
        texts = [x["text"] for x in self.entry()["items"]]
        self.assertIn(f"응답 시간 {stdreq.NUM_SLOT}초 이내로 조회", texts)

    def test_number_slot_only_for_differing_quantities(self):
        from collections import Counter
        got = stdreq._rep(Counter({"제3자에게 제공 금지, SHA-256 이상 사용, 로그 1년 보관": 2,
                                   "제3자에게 제공 금지, SHA-256 이상 사용, 로그 2년 보관": 1}), None)
        self.assertEqual(got, f"제3자에게 제공 금지, SHA-256 이상 사용, 로그 {stdreq.NUM_SLOT}년 보관")
        self.assertEqual(stdreq._rep(Counter({"동시 사용자 500명": 2}), None), "동시 사용자 500명")   # 한 표현뿐
        # 수치 칸 후보: 기술 이름·조항 번호 안의 숫자는 아님 (숫자 중간부터 다시 잡지도 않음)
        self.assertEqual(stdreq._NUM.findall("SHA-256, 최소 1년, 100만명, 제3자, 제16조, 3.5초, 1,000건, ISO27001"),
                         ["1", "100", "3.5", "1,000"])

    def test_org_name_surface_not_used(self):
        self.mk("E", "마기관", "○ 가기관 전용 예산 연계 기능")
        texts = [x["text"] for x in stdreq.build_entry(list(Requirement.objects.values_list("pk", flat=True)),
                                                       ["가기관"])["items"]]
        self.assertFalse(any("가기관" in t for t in texts))

    def test_too_few_orgs(self):
        self.assertIsNone(stdreq.build_entry([self.reqs[0].pk, self.reqs[4].pk], []))   # 한 기관
        drop = [self.reqs[i].project_id for i in (0, 1, 4)]
        self.assertIsNone(self.entry(exclude_projects=drop))   # 다·라 두 기관만 남음

    def test_render(self):
        e = {"items": [{"text": "가 기능", "common": True, "level": 0}, {"text": "나 기능", "common": False, "level": 1}]}
        self.assertEqual(stdreq.render(e), "○ 가 기능")
        self.assertEqual(stdreq.render(e, optional=True), "○ 가 기능\n  - 나 기능")

    def test_build_command_keeps_reviewed(self):
        call_command("build_std_reqs", "--field", "ERP", stdout=StringIO())
        e = StdRequirement.objects.get(field="ERP")
        self.assertEqual((e.name, e.n_orgs, e.status), ("예산편성 관리", 4, "auto"))
        e.items = [{"text": "검토한 항목", "n": 4, "share": 1, "common": True, "level": 0, "pos": 0}]
        e.status = StdRequirement.Status.REVIEWED
        e.save()
        out = StringIO()
        call_command("build_std_reqs", "--field", "ERP", stdout=out)
        e.refresh_from_db()
        self.assertEqual(e.items[0]["text"], "검토한 항목")   # 검토한 글은 그대로
        self.assertIn("표준 요구사항 1개", out.getvalue())
        out = StringIO()
        call_command("build_std_reqs", "--show", "예산", stdout=out)
        self.assertIn("검토한 항목", out.getvalue())
