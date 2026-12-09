"""초안 만들기 마법사: 비교 범위(분야+사업유형 → 분야 → 전체), 후보·체크, 단계 이동, 초안 만들기, Word 내려받기"""
import io

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from . import drafting, gaps, style, wizard
from .models import Document, Draft, Notice, Project, Requirement, Source
from .tests import StaffMixin

DETAIL = "○ 사용자별 권한을 부여하여야 함\n○ 권한 변경 이력을 남겨야 함"


class DetailBlocksTests(SimpleTestCase):
    def test_inline_bullets_split(self):
        got = drafting.detail_blocks("ㅇ 성능 개발 방안 제시 ㅇ 성능테스트 실시 ○ 결과 보고", style.DEFAULT)
        self.assertEqual(got, ["○ 성능 개발 방안 제시", "○ 성능테스트 실시", "○ 결과 보고"])


@override_settings(STYLE_REF="")
class WizardTests(StaffMixin, TestCase):
    def mk(self, name, fields, biz, reqs):
        p = Project.objects.create(key=name, name=name, demand_org="OO", fields=fields, field=fields[0], biz_type=biz)
        n = Notice.objects.create(source=Source.MANUAL, notice_no=name, title=name, project=p)
        d = Document.objects.create(notice=n, file_name="r.hwp", kind=Document.Kind.RFP)
        for i, (cat, rid, rn) in enumerate(reqs):
            Requirement.objects.create(document=d, project=p, seq=i, req_id=rid, category=cat, name=rn,
                                       detail=f"{DETAIL}\n○ {rn} 제공하여야 함")
        return p

    def setUp(self):
        from unittest import mock
        cache.clear()
        super().setUp()
        self.enterContext(mock.patch.object(wizard, "MIN_BIZ_POOL", 3))   # 테스트 사업이 몇 개뿐이라 낮춤
        sfr, ser = "기능 요구사항", "보안 요구사항"
        common = [(sfr, "SFR-001", "권한 관리"), (sfr, "SFR-002", "통합 검색"), (ser, "SER-001", "개인정보 보호")]
        for i in range(3):
            self.mk(f"ERP 고도화 {i}", ["ERP"], "고도화", common)
        self.mk("ERP 신규 0", ["ERP"], "신규 구축", [(sfr, "SFR-001", "예산 편성"), (sfr, "SFR-002", "권한 관리")])
        self.mk("ERP 신규 1", ["ERP"], "신규 구축", [(sfr, "SFR-001", "예산 편성")])

    def test_pool_scope(self):
        self.assertEqual(gaps.pool(["ERP"], "고도화")[1], "field_biz")
        self.assertEqual(len(gaps.pool(["ERP"], "고도화")[0]), 3)
        self.assertEqual(gaps.pool(["ERP"], "신규 구축")[1], "field")   # 2개뿐 → 분야만
        self.assertEqual(gaps.pool(["ERP"], "고도화", min_biz=4)[1], "field")
        self.assertEqual(gaps.pool(["업무포털"], "고도화")[1], "all")

    def test_candidates_only_chosen_categories(self):
        res = wizard.candidates("ERP", "고도화", [], [])
        cats = [c for c, _, _ in res["groups"]]
        self.assertEqual(cats, ["SFR"])
        names = [r["name"] for r in res["groups"][0][2]]
        self.assertIn("권한 관리", names)
        self.assertTrue(all(r["checked"] for r in res["groups"][0][2]))
        res = wizard.candidates("ERP", "고도화", ["SER"], ["통합 검색", "전자결재 연계"])
        self.assertEqual([c for c, _, _ in res["groups"]], ["SFR", "SER"])
        self.assertEqual(res["groups"][0][2][0]["name"], "통합 검색")   # 꼭 넣을 기능이 맨 위
        self.assertEqual(res["missing"], ["전자결재 연계"])

    def test_vague_names_dropped_and_small_biz_pool_widens(self):
        self.mk("ERP 고도화 X", ["ERP"], "고도화", [("기능 요구사항", "SFR-009", "일반사항")])
        self.mk("ERP 고도화 Y", ["ERP"], "고도화", [("기능 요구사항", "SFR-009", "일반사항")])
        names = [r["name"] for r in wizard.candidates("ERP", "고도화", [], [])["groups"][0][2]]
        self.assertNotIn("일반사항", names)
        wizard.MIN_BIZ_POOL = 99   # setUp 의 mock.patch 가 끝나면 되돌림
        self.assertEqual(wizard.candidates("ERP", "고도화", [], [])["scope"], "field")

    def post(self, **data):
        return self.client.post("/drafts/wizard/", data)

    def test_steps_and_create(self):
        self.assertContains(self.client.get("/drafts/wizard/"), "1. 사업유형 선택")
        # 1단계를 비우고 다음 → 1단계에 머묾
        self.assertContains(self.post(seen1="1", go="2"), "1. 사업유형 선택")
        r = self.post(seen1="1", system="ERP", biz_type="고도화", go="2")
        self.assertContains(r, "2. 기본정보 입력")
        self.assertNotContains(r, "필수 항목입니다")   # 처음 보는 단계에서는 오류를 띄우지 않음
        base = dict(seen1="1", system="ERP", biz_type="고도화", seen2="1", title="우리 ERP 고도화", org="우리공사",
                    period="8개월", style_ref="")
        r = self.post(**base, go="3")
        self.assertContains(r, "3. 기준설정")
        self.assertContains(r, "고도화 사업 <b>3개</b>")
        sig = r.context["sig"]
        picks = [row["key"] for _, _, rows in r.context["res"]["groups"] for row in rows if row["on"]]
        self.assertEqual(Draft.objects.count(), 0)   # 만들기 전에는 저장하지 않음
        cats = r.context["cats"]
        r = self.post(**base, seen3="1", cats=cats, sig=sig, pick=picks, go="create")
        d = Draft.objects.get()
        self.assertRedirects(r, f"/drafts/{d.pk}/")
        self.assertEqual((d.biz_type, d.meta["org"], d.meta["period"]), ("고도화", "우리공사", "8개월"))
        items = list(d.items.all())
        self.assertEqual(len(items), len(picks))
        self.assertEqual(len({i.req_id for i in items}), len(items))
        auth = next(i for i in items if i.name == "권한 관리")
        self.assertEqual((auth.req_id, auth.assist), ("SFR-001", "similar"))
        self.assertIn("권한 변경 이력", auth.detail)
        self.assertTrue(auth.definition and auth.output)
        self.assertTrue(any(i.category == "SER" for i in items))   # 고도화 기본 분류에 보안이 있음

    def test_changed_criteria_resets_picks(self):
        base = dict(seen1="1", system="ERP", biz_type="고도화", seen2="1", title="T", style_ref="", seen3="1")
        r = self.post(**base, cats=["SER"], sig="old", pick=[], go="create")
        self.assertEqual(Draft.objects.count(), 0)
        self.assertContains(r, "기준이 바뀌어")

    def test_back_keeps_values(self):
        r = self.post(seen1="1", system="ERP", biz_type="고도화", seen2="1", title="남는 사업명", style_ref="", go="1")
        self.assertContains(r, 'value="남는 사업명"')   # 숨은 칸으로 들고 다님

    def test_docx_export(self):
        from docx import Document as Docx
        base = dict(seen1="1", system="ERP", biz_type="고도화", seen2="1", title="워드 사업", org="우리공사", style_ref="")
        r = self.post(**base, go="3")
        picks = [row["key"] for _, _, rows in r.context["res"]["groups"] for row in rows if row["on"]]
        self.post(**base, seen3="1", cats=r.context["cats"], sig=r.context["sig"], pick=picks, go="create")
        d = Draft.objects.get()
        r = self.client.get(f"/drafts/{d.pk}/export.docx")
        self.assertEqual(r.status_code, 200)
        doc = Docx(io.BytesIO(r.content))
        text = "\n".join(c.text for t in doc.tables for row in t.rows for c in row.cells)
        self.assertIn("우리공사", text)
        self.assertIn("SFR-001", text)
        self.assertIn("권한 변경 이력", text)

    def test_draft_form_edits_meta(self):
        d = Draft.objects.create(title="T", system="ERP", owner=self.user, meta={"org": "A"})
        self.client.post(f"/drafts/{d.pk}/edit/", {"title": "T", "system": "ERP", "biz_type": "신규 구축",
                                                     "org": "", "budget": "10억", "style_ref": "", "memo": ""})
        d.refresh_from_db()
        self.assertEqual((d.biz_type, d.meta), ("신규 구축", {"budget": "10억"}))
