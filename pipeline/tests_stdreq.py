"""표준 요구사항 사전 (stdreq): 세부내용을 항목으로 나누기, 여러 기관에 공통인 항목 고르기, 사전 만들기 명령"""
import re
from io import StringIO

from django.core.cache import cache
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from . import stdreq
from .models import Document, Notice, Project, Requirement, Source, StdRequirement
from .tests import StaffMixin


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


class TrendSeriesTests(SimpleTestCase):
    def test_series_and_rising(self):
        pool = {i: ("2025H1" if i < 20 else "2025H2" if i < 40 else "2026H1" if i < 60 else "2026H2") for i in range(80)}
        pool[99] = ""   # 확인일 없는 사업은 셈에서 빠짐
        pids = [0, 20, 40, 41, 42, 43, 60, 61, 62, 63, 99]
        tr = stdreq.series(pids, pool)
        self.assertEqual(tr, {"2025H1": 0.05, "2025H2": 0.05, "2026H1": 0.2, "2026H2": 0.2})
        self.assertEqual(stdreq.late_hits(pids, pool, tr), 8)
        self.assertTrue(stdreq.is_rising(tr, 8))
        self.assertFalse(stdreq.is_rising(tr, 3))                 # 최근에 실제로 나온 곳이 적으면 잡음
        self.assertFalse(stdreq.is_rising({"2025H1": 0.3, "2025H2": 0.3, "2026H1": 0.6, "2026H2": 0.6}))  # 원래 흔함
        self.assertFalse(stdreq.is_rising({"2025H1": 0.0, "2025H2": 0.1, "2026H1": 0.2, "2026H2": 0.05}))  # 다시 줄어듦
        self.assertFalse(stdreq.is_rising({"2025H1": 0.0, "2026H1": 0.2}))   # 반기가 넷 미만
        self.assertEqual(stdreq.series([0], {i: "2025H1" for i in range(5)}), {})   # 사업이 너무 적은 반기는 빼고
        self.assertEqual(stdreq.label("2026H2"), "26 하반기")

    def test_parse_items_keeps_counts(self):
        old = [{"text": "가 기능", "n": 5, "share": 0.5, "common": True, "level": 0, "pos": 0},
               {"text": "나 기능", "n": 3, "share": 0.3, "common": False, "level": 1, "pos": 1}]
        e = StdRequirement(items=old)
        self.assertEqual(stdreq.items_text(e, True), "가 기능")
        self.assertEqual(stdreq.items_text(e, False), "- 나 기능")
        got = stdreq.parse_items("가 기능\n\n- 새 하위 기능", "나 기능", old)
        self.assertEqual([(x["text"], x["n"], x["common"], x["level"]) for x in got],
                         [("가 기능", 5, True, 0), ("새 하위 기능", 0, True, 1), ("나 기능", 3, False, 0)])

    def test_theme_patterns_word_bounded(self):
        rag = re.compile(stdreq.THEMES["RAG·지식검색"], re.I)
        self.assertTrue(rag.search("RAG 기반 검색"))
        self.assertFalse(rag.search("Storage 관리") or rag.search("coverage 측정"))


def mk_req(name, org, req_name, detail, first_seen=None, field="ERP"):
    p = Project.objects.create(key=name, name=name, demand_org=org, fields=[field], field=field, biz_type="고도화",
                               first_seen=first_seen)
    n = Notice.objects.create(source=Source.MANUAL, notice_no=name, title=name, project=p)
    d = Document.objects.create(notice=n, file_name="r.hwp", kind=Document.Kind.RFP)
    return Requirement.objects.create(document=d, project=p, seq=1, req_id="SFR-001", category="기능 요구사항",
                                      name=req_name, detail=detail)


class ThemeTests(TestCase):
    def test_build_themes_all_optional_sorted_by_orgs(self):
        cache.clear()
        for i, org in enumerate(["가기관", "나기관", "다기관"]):
            extra = "\n○ 답변 근거 문서 표시 기능" if i else ""
            mk_req(f"P{i}", org, "생성형 AI 챗봇 구축", "○ 질의응답 이력 관리 기능\n○ 금칙어 필터링 기능" + extra)
        mk_req("S", "라기관", "스토리지(Storage) 관리", "○ 용량 관리 기능")
        got = stdreq.build_themes(["가기관"], themes={"생성형 AI": stdreq.THEMES["생성형 AI"],
                                                     "RAG·지식검색": stdreq.THEMES["RAG·지식검색"]})
        self.assertEqual([t["theme"] for t in got], ["생성형 AI"])   # Storage 는 RAG 가 아님
        e = got[0]["entry"]
        self.assertEqual((e["name"], e["n_orgs"]), ("생성형 AI 도입", 3))
        self.assertTrue(all(not x["common"] and x["level"] == 0 for x in e["items"]))
        self.assertEqual([x["n"] for x in e["items"]], [3, 3, 2])   # 많은 기관에 나온 것부터


class StdWizardTests(StaffMixin, TestCase):
    """사전이 있으면 마법사 초안·자동 완성이 공통 항목을 넣음 (없으면 예전처럼 한 건에서)"""
    def setUp(self):
        from unittest import mock

        from . import wizard
        cache.clear()
        super().setUp()
        self.enterContext(mock.patch.object(wizard, "MIN_BIZ_POOL", 3))
        for i in range(3):
            mk_req(f"ERP 고도화 {i}", f"{i}기관", "권한 관리", "○ 사용자별 권한을 부여하여야 함\n○ 기관 고유 문장")
            Requirement.objects.create(document=Document.objects.get(notice__notice_no=f"ERP 고도화 {i}"),
                                       project=Project.objects.get(key=f"ERP 고도화 {i}"), seq=2, req_id="SFR-002",
                                       category="기능 요구사항", name="통합 검색", detail="○ 한 건의 검색 문장")
        rid = Requirement.objects.filter(name="권한 관리").first().pk
        key = stdreq.member_keys("ERP")[rid]
        self.std = StdRequirement.objects.create(
            field="ERP", key=key, category="SFR", name="권한 관리", definition="사용자와 메뉴의 권한을 관리하는 기능",
            items=[{"text": "역할별 메뉴 권한 부여 기능", "n": 3, "share": 1, "common": True, "level": 0, "pos": 0},
                   {"text": "권한 변경 이력 조회", "n": 2, "share": 0.6, "common": True, "level": 1, "pos": 1},
                   {"text": "권한 위임 기능", "n": 1, "share": 0.3, "common": False, "level": 0, "pos": 2}],
            outputs=["권한 매트릭스"], n_orgs=3)
        self.theme = StdRequirement.objects.create(
            field=stdreq.THEME_FIELD, theme="생성형 AI", key="생성형ai", category="SFR", name="생성형 AI 도입",
            items=[{"text": "답변 근거 문서 표시", "n": 4, "share": 0.4, "common": False, "level": 0, "pos": 0}],
            n_orgs=4, rising=True, trend={"2025H1": 0.05, "2025H2": 0.06, "2026H1": 0.15, "2026H2": 0.2})

    def test_attach_by_members(self):
        from . import wizard
        rows = {r["name"]: r for _, _, rs in wizard.candidates("ERP", "고도화", [], [])["groups"] for r in rs}
        self.assertEqual(rows["권한 관리"]["std"], self.std.pk)
        self.assertIsNone(rows["통합 검색"]["std"])
        other = StdRequirement.objects.create(field="ERP", key="다른묶음", category="SFR", name="통합 검색", n_orgs=3,
                                              items=[{"text": "검색", "n": 3, "share": 1, "common": True, "level": 0, "pos": 0}])
        rows = {r["name"]: r for _, _, rs in wizard.candidates("ERP", "고도화", [], [])["groups"] for r in rs}
        self.assertIsNone(rows["통합 검색"]["std"])   # 분야 묶음은 있는데 사전에 없음 → 이름이 같아도 붙이지 않음
        self.assertEqual(stdreq.Index("ERP").find("통합검색").pk, other.pk)   # 이름으로 찾기는 묶음에 없을 때만 씀
        self.std.status = StdRequirement.Status.HIDDEN
        self.std.save()
        rows = {r["name"]: r for _, _, rs in wizard.candidates("ERP", "고도화", [], [])["groups"] for r in rs}
        self.assertIsNone(rows["권한 관리"]["std"])          # 쓰지 않음은 안 씀

    def test_wizard_draft_uses_std_and_trend(self):
        from .models import Draft
        base = dict(seen1="1", system="ERP", biz_type="고도화", seen2="1", source="standard", seen3="1",
                    title="우리 ERP 고도화", org="우리공사", period="8개월", style_ref="")
        r = self.client.post("/drafts/wizard/", {**base, "go": "4"})
        self.assertContains(r, "최근 늘어나는 요구사항")
        self.assertContains(r, "생성형 AI 도입")
        self.assertContains(r, "25 상반기 5% → 25 하반기 6%")
        self.assertFalse(r.context["trend"][0]["on"])   # 처음엔 체크하지 않음
        picks = [row["key"] for _, _, rows in r.context["res"]["groups"] for row in rows if row["on"]]
        r = self.client.post("/drafts/wizard/", {**base, "seen4": "1", "cats": r.context["cats"], "sig": r.context["sig"],
                                                 "pick": picks, "trend": [self.theme.pk], "go": "create"})
        d = Draft.objects.get()
        items = {i.name: i for i in d.items.all()}
        auth = items["권한 관리"]
        self.assertEqual(auth.assist, "std")
        self.assertIn("역할별 메뉴 권한 부여 기능", auth.detail)
        self.assertIn("  - 권한 변경 이력 조회", auth.detail)
        self.assertNotIn("권한 위임", auth.detail)            # 선택 항목은 안 넣음
        self.assertNotIn("기관 고유 문장", auth.detail)
        self.assertEqual(auth.definition, "사용자와 메뉴의 권한을 관리하는 기능")
        self.assertEqual(items["통합 검색"].assist, "similar")   # 사전에 없으면 한 건에서
        self.assertEqual(items["생성형 AI 도입"].assist, "std")
        self.assertIn("답변 근거 문서 표시", items["생성형 AI 도입"].detail)

    def test_autofill_prefers_std(self):
        from . import drafting
        res = drafting.autofill("SFR", "권한 관리", field="ERP")
        self.assertEqual(res["source"]["kind"], "std")
        self.assertIn("역할별 메뉴 권한 부여 기능", res["detail"])
        self.assertEqual(res["definition"], "사용자와 메뉴의 권한을 관리하는 기능")
        self.assertEqual([c["req_id"] for c in res["candidates"][:2]], ["공통 항목", "선택 항목"])
        self.assertEqual(res["candidates"][1]["items"], ["○ 권한 위임 기능"])
        self.assertNotEqual(drafting.autofill("SFR", "권한 관리")["source"]["kind"], "std")   # 분야를 모르면 예전대로
        self.assertEqual(drafting.detail_source("○ 가", "", "std"), "std")
        self.assertEqual(drafting.detail_source("○ 가", "std"), "std")


class StdReviewTests(StaffMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.e = StdRequirement.objects.create(
            field="ERP", key="권한관리", category="SFR", name="권한 관리", n_orgs=9,
            items=[{"text": "가 기능", "n": 5, "share": 0.5, "common": True, "level": 0, "pos": 0}])
        self.other = StdRequirement.objects.create(field="ERP", key="검색", category="SFR", name="통합 검색", n_orgs=3)
        self.url = f"/manage/std-reqs/{self.e.pk}/"

    def test_targets_per_field(self):
        from unittest import mock
        portal = StdRequirement.objects.create(field="업무포털", key="게시판", category="SFR", name="게시판", n_orgs=1)
        with mock.patch.object(stdreq, "REVIEW_TOP", 1):
            self.assertEqual(stdreq.review_targets(), {self.e.pk, portal.pk})   # 기관 수가 적어도 분야마다 뽑힘

    def test_staff_only(self):
        self.assertEqual(self.client.get("/manage/std-reqs/").status_code, 403)
        self.assertEqual(self.client.post(self.url, {"action": "hide", "name": "x"}).status_code, 403)

    def test_review_hide_reset(self):
        self.user.is_staff = True
        self.user.save()
        r = self.client.get("/manage/std-reqs/")
        self.assertContains(r, "검토 진행: <b>0 / 2</b>")
        self.assertContains(r, "검토 대상")
        self.assertContains(self.client.get(self.url), "가 기능")
        r = self.client.post(self.url, {"action": "review_next", "name": "권한 관리", "definition": "권한 기능",
                                        "outputs": "권한표, 화면설계서", "common": "가 기능\n- 나 기능", "optional": ""})
        self.assertRedirects(r, f"/manage/std-reqs/{self.other.pk}/")   # 다음 검토 대상
        self.e.refresh_from_db()
        self.assertEqual((self.e.status, self.e.reviewed_by, self.e.outputs), ("reviewed", self.user, ["권한표", "화면설계서"]))
        self.assertEqual([(x["text"], x["n"], x["level"]) for x in self.e.items], [("가 기능", 5, 0), ("나 기능", 0, 1)])
        self.client.post(self.url, {"action": "review", "name": "권한 관리", "common": "", "optional": ""})
        self.e.refresh_from_db()
        self.assertEqual(len(self.e.items), 2)   # 항목을 다 지우고 검토 완료는 안 됨
        self.client.post(self.url, {"action": "hide", "name": "권한 관리", "common": "가 기능", "optional": ""})
        self.e.refresh_from_db()
        self.assertEqual(self.e.status, "hidden")
        self.client.post(self.url, {"action": "reset"})
        self.e.refresh_from_db()
        self.assertEqual((self.e.status, self.e.reviewed_by), ("auto", None))


class BlocksTests(SimpleTestCase):
    def test_orphan_sub_item_promoted(self):
        e = {"items": [{"text": "가", "common": False, "level": 0}, {"text": "가-1", "common": True, "level": 1},
                       {"text": "나", "common": True, "level": 0}, {"text": "나-1", "common": True, "level": 1}]}
        self.assertEqual(stdreq.blocks(e), ["○ 가-1", "○ 나", "  - 나-1"])
        self.assertEqual(stdreq.blocks(e, optional=True), ["○ 가"])


class ApplyDraftsTests(TestCase):
    def setUp(self):
        self.e = StdRequirement.objects.create(
            field="ERP", key="근태관리", category="SFR", name="근태관리", n_orgs=9,
            items=[{"text": "출퇴근 관리", "n": 5, "share": 0.5, "common": True, "level": 0, "pos": 0}])

    def run_cmd(self, rows):
        import json
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)
        self.addCleanup(__import__("os").unlink, f.name)
        out, err = StringIO(), StringIO()
        call_command("apply_std_drafts", f.name, stdout=out, stderr=err)
        return out.getvalue() + err.getvalue()

    def test_apply_marks_drafted_keeps_counts_and_rebuild_keeps_text(self):
        row = {"field": "ERP", "key": "근태관리", "name": "근태관리", "definition": "근태 기능", "outputs": ["화면설계서"],
               "common": ["출퇴근 관리", "- 근무시간 관리 기능"], "optional": ["연차 촉진 기능"]}
        self.assertIn("넣음 1개", self.run_cmd([row]))
        self.e.refresh_from_db()
        self.assertEqual(self.e.status, "drafted")
        self.assertEqual([(x["text"], x["n"], x["level"], x["common"]) for x in self.e.items],
                         [("출퇴근 관리", 5, 0, True), ("근무시간 관리 기능", 0, 1, True), ("연차 촉진 기능", 0, 0, False)])
        # 사람이 이미 본 것은 덮어쓰지 않음, 문제 있는 글은 넣지 않음
        self.e.status = StdRequirement.Status.REVIEWED
        self.e.save()
        self.assertIn("건너뜀 1개", self.run_cmd([{**row, "name": "바뀐 이름"}]))
        self.e.status = StdRequirement.Status.DRAFTED
        self.e.save()
        self.assertIn("전화번호", self.run_cmd([{**row, "common": ["담당 02-123-4567"]}]))
        self.assertIn("글머리", self.run_cmd([{**row, "common": ["￮ 출퇴근 관리"]}]))
        self.e.refresh_from_db()
        self.assertEqual(self.e.name, "근태관리")

    def test_drafted_counts_as_todo(self):
        from django.contrib.auth.models import User
        other = StdRequirement.objects.create(field="ERP", key="급여", category="SFR", name="급여관리", n_orgs=3,
                                              status=StdRequirement.Status.DRAFTED)
        u = User.objects.create_user("st", password="pw-test-only", is_staff=True)
        self.client.force_login(u)
        self.assertContains(self.client.get("/manage/std-reqs/"), "검토 진행: <b>0 / 2</b>")
        r = self.client.get("/manage/std-reqs/?only=target&todo=1")
        self.assertContains(r, "Claude 정리(확인 전)")
        r = self.client.post(f"/manage/std-reqs/{self.e.pk}/", {"action": "review_next", "name": "근태관리",
                                                                "common": "출퇴근 관리", "optional": ""})
        self.assertRedirects(r, f"/manage/std-reqs/{other.pk}/")   # Claude 정리도 다음 대상
        self.assertContains(self.client.get("/manage/std-reqs/"), "검토 진행: <b>1 / 2</b>")


class RenameRowsTests(TestCase):
    """사전에서 고친 이름을 마법사 후보 이름으로 (그 항목의 묶음 자체일 때만, 원문 요구사항은 그대로)"""
    def test_rename_rows(self):
        from .models import StdRequirement as S
        from . import stdreq
        mk = lambda key, name, st: S.objects.create(field="ERP", key=key, name=name, category="QUR", status=st).pk  # noqa: E731
        fixed = mk("품질관리요구사항명세", "결함 분석 및 개선", S.Status.DRAFTED)
        auto = mk("품질보증", "품질 보증 활동", S.Status.AUTO)
        same = mk("데이터표준관리", "데이터 표준 관리", S.Status.REVIEWED)
        rows = [{"name": "품질관리(기술부문) 요구사항 명세", "std": fixed},
                {"name": "구성관리", "std": fixed},              # 다른 묶음에 붙은 항목 → 이름 안 바꿈
                {"name": "품질보증", "std": auto},               # 자동 생성 → 안 바꿈
                {"name": "데이터 표준 관리", "std": same},        # 이름을 고치지 않음
                {"name": "일정관리", "std": None}]
        stdreq.rename_rows(rows)
        self.assertEqual([r["name"] for r in rows],
                         ["결함 분석 및 개선", "구성관리", "품질보증", "데이터 표준 관리", "일정관리"])
        self.assertEqual(rows[0]["orig_name"], "품질관리(기술부문) 요구사항 명세")
        self.assertNotIn("orig_name", rows[1])


class MajorityKeyTests(SimpleTestCase):
    """후보 → 사전 항목 연결: 사전 있는 묶음끼리가 아니라 전체에서 가장 많은 묶음 (2026-12-14)"""
    def test_majority_wins_even_without_entry(self):
        std = {"하도급관리": 1}
        # 96% 가 사전 없는 같은 이름 묶음 → 4% 뿐인 '하도급 관리' 항목을 붙이지 않음
        mine = ["보안관리지침준수"] * 24 + ["하도급관리"]
        self.assertEqual(stdreq.majority_key(mine, std, "보안관리지침 준수"), "보안관리지침준수")
        self.assertIsNone(std.get(stdreq.majority_key(mine, std, "보안관리지침 준수")))
        self.assertEqual(stdreq.majority_key(["하도급관리"] * 3 + ["기타"], std, "하도급 관리"), "하도급관리")

    def test_tie_needs_similar_entry_name(self):
        std = {"장애복구테스트": 1, "전자문서관리시스템": 2}
        names = {"장애복구테스트": "장애 복구 테스트", "전자문서관리시스템": "ECM 전자문서 관리 시스템"}
        self.assertEqual(stdreq.majority_key(["장애복구", "장애복구테스트"], std, "장애복구", names), "장애복구테스트")
        # 글자 쌍이 들어 있어도 순서가 다르면(시스템관리 ↔ 관리시스템) 같은 요구사항 아님
        self.assertIsNone(stdreq.majority_key(["시스템관리", "전자문서관리시스템"], std, "시스템관리", names))
        # 키는 비슷해도 항목 이름이 다르면 붙이지 않음
        self.assertIsNone(stdreq.majority_key(["품질관리", "형상관리"], {"품질관리": 3}, "품질 관리",
                                              {"품질관리": "형상관리 계획"}))
