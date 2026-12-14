"""마법사 검증(eval_wizard): 정답으로 떼어 둔 사업이 비교 대상에 새어 들지 않는지, 맞춰 보기"""
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase

from . import stdreq, wizard
from .management.commands import eval_wizard as ev
from .models import Document, Draft, Notice, Project, Requirement, Source, StdRequirement
from .tests import StaffMixin

SFR, SER = "기능 요구사항", "보안 요구사항"
COMMON = [(SFR, "SFR-001", "권한 관리"), (SFR, "SFR-002", "통합 검색"), (SER, "SER-001", "개인정보 보호")]


class Base(TestCase):
    def mk(self, name, org, reqs):
        p = Project.objects.create(key=name, name=name, demand_org=org, fields=["ERP"], field="ERP", biz_type="고도화")
        n = Notice.objects.create(source=Source.MANUAL, notice_no=name, title=name, project=p)
        d = Document.objects.create(notice=n, file_name="r.hwp", kind=Document.Kind.RFP)
        for i, (cat, rid, rn) in enumerate(reqs):
            Requirement.objects.create(document=d, project=p, seq=i, req_id=rid, category=cat, name=rn, detail="○ 함")
        return p, d

    def setUp(self):
        cache.clear()
        super().setUp()
        self.enterContext(mock.patch.object(wizard, "MIN_BIZ_POOL", 3))
        for i in range(3):
            self.mk(f"ERP 고도화 {i}", f"기관{i}", COMMON)
        # '예산 편성'은 정답 사업과 다른 한 곳에만 → 정답을 빼면 두 곳이 안 되어 후보에서 빠져야 함
        self.mk("다른 기관 사업", "기관9", COMMON + [(SFR, "SFR-009", "예산 편성")])
        self.held, self.held_doc = self.mk("정답 사업", "우리기관", [*COMMON, (SFR, "SFR-010", "예산 편성"),
                                                                   (SFR, "SFR-011", "일반사항")])



class EvalWizardTests(Base):
    def names(self, exclude=()):
        res = wizard.candidates("ERP", "고도화", wizard.DEFAULT_CATS["고도화"], [], exclude=exclude)
        return {r["name"] for _, _, rows in res["groups"] for r in rows}

    def test_exclude_removes_held_out_support(self):
        self.assertIn("예산 편성", self.names())
        self.assertNotIn("예산 편성", self.names(exclude=[self.held.pk]))

    def test_excluded_covers_same_org_and_copies(self):
        same_org, _ = self.mk("우리기관 작년 사업", "우리기관", COMMON)
        copy_p, copy_d = self.mk("사본 문서 사업", "기관8", [])
        copy_d.duplicate_of = self.held_doc
        copy_d.save()
        ex = ev.excluded(self.held)
        self.assertTrue({self.held.pk, same_org.pk, copy_p.pk} <= ex)
        self.assertNotIn(same_org.pk, ev.excluded(self.held, keep_same_org=True) - {copy_p.pk, self.held.pk})

    def test_evaluate_matches_truth(self):
        truth = ev.truth_of(self.held)
        self.assertNotIn("일반사항", [t["name"] for t in truth])   # 뜻 없는 이름은 정답에서 뺌
        r = ev.evaluate(self.held, truth)
        hit = {t["name"]: t["hit"] for t in r["truth"]}
        self.assertTrue(hit["권한 관리"]["checked"])
        self.assertEqual(hit["예산 편성"], {"checked": False, "visible": False, "shown": False, "pool": False})
        self.assertTrue(all(c["in_truth"] for c in r["checked"]))

    def test_draft_eval_rolls_back_and_holds_out(self):
        """--draft: 초안·임시 사용자·사전 덮어쓰기는 남지 않고, '정답 빼고 만든 사전'에는 정답 사업 내용이 없음"""
        Requirement.objects.filter(name="권한 관리").update(detail="○ 사용자별 권한을 부여\n○ 권한 변경 이력을 저장")
        item = {"text": "사용자별 권한을 부여", "n": 3, "share": 1, "common": True, "level": 0, "pos": 0}
        std = StdRequirement.objects.create(field="ERP", key="권한관리", name="권한 관리", category="SFR", items=[item])
        r = ev.evaluate(self.held, ev.truth_of(self.held))
        row = next(x for x in r["shown"] if x["name"] == "권한 관리")
        row["std"] = std.pk
        members = {("ERP", "권한관리"): list(Requirement.objects.filter(name="권한 관리").values_list("pk", flat=True))}
        with mock.patch.object(ev, "_rebuild_std", wraps=ev._rebuild_std) as rebuild:
            got = ev.evaluate_draft(r, [], members)
        self.assertEqual(rebuild.call_args_list[0].args[3], r["ex"])
        scored = next(x for x in got["rows"] if x["assist"] == "std")
        self.assertEqual(scored["실제 초안"]["n"], 1)
        self.assertEqual(scored["정답 빼고 만든 사전"]["n"], 2)
        self.assertEqual(scored["사전 없이 (한 건)"]["assist"], "similar")
        std.refresh_from_db()
        self.assertEqual(std.items, [item])
        self.assertFalse(Draft.objects.exists())
        self.assertFalse(get_user_model().objects.filter(username="eval_wizard_tmp").exists())


class SourcePickTests(Base):
    def test_representative_prefers_shared_items(self):
        """DB 에서 먼저 나오는 것이 아니라 다른 기관들과 항목이 겹치는 것에서 가져옴"""
        shared = "○ 사용자별 권한을 부여\n○ 권한 변경 이력을 저장"
        rids = list(Requirement.objects.filter(name="권한 관리").order_by("pk").values_list("pk", flat=True))
        Requirement.objects.filter(pk__in=rids).update(detail=shared)
        Requirement.objects.filter(pk=rids[0]).update(detail="○ 전혀 다른 장비를 납품\n○ 현장 설치를 지원")
        self.assertEqual(stdreq.representative(rids, str), rids[1])
        self.assertIsNone(stdreq.representative(rids[:1], str))
        res = wizard.candidates("ERP", "고도화", [], [])
        row = next(r for _, _, rows in res["groups"] for r in rows if r["name"] == "권한 관리")
        owner = get_user_model().objects.create(username="u")
        draft = wizard.create_draft(owner, {"title": "t", "system": "ERP", "biz_type": "고도화"}, [row], [])
        self.assertIn("권한 변경 이력", draft.items.get().detail)


class WizardFilterTests(Base):
    """마법사 후보 거르기: 뜻 없는 이름은 화면 이름으로도 빼기, 처음 보이는 개수 뒤는 '더 보기'(체크 안 함)"""

    def setUp(self):
        super().setUp()
        StaffMixin.setUp(self)   # StaffMixin.setUp 은 super() 를 부르지 않아 따로 부름 (로그인)

    def test_is_vague(self):
        for n in ("공통사항", "1. 일반 요구사항", "기타", "공통 요건", "일반사항(보안)"):
            self.assertTrue(wizard.is_vague(n), n)
        for n in ("공통 기능", "성능 일반", "기타소득 관리", "일반회계"):
            self.assertFalse(wizard.is_vague(n), n)

    def test_vague_shown_name_dropped(self):
        # 묶음 대표는 먼저 들어온 '유지관리범위공통사항'이지만 많이 쓴 이름(화면 이름)은 '공통사항'
        for i in range(3):
            self.mk(f"공통 {i}", f"공통기관{i}", [(SFR, "SFR-020", "유지관리 범위 공통사항" if i == 0 else "공통사항")])
        res = wizard.candidates("ERP", "고도화", ["SER"], [])
        self.assertNotIn("공통사항", [r["name"] for _, _, rows in res["groups"] for r in rows])

    def test_more_rows_not_checked(self):
        with mock.patch.object(wizard, "SHOW", {"SFR": 1}):
            res = wizard.candidates("ERP", "고도화", ["SER"], [])
        sfr = dict((c, rows) for c, _, rows in res["groups"])["SFR"]
        self.assertEqual([r["more"] for r in sfr], [False] + [True] * (len(sfr) - 1))
        self.assertFalse(any(r["checked"] for r in sfr if r["more"]))

    def test_wizard_page_folds_more(self):
        """4단계 화면: 처음 보이는 개수 뒤의 후보는 접힌 '후보 더 보기' 안에, 체크 안 된 채로"""
        base = dict(seen1="1", system="ERP", biz_type="고도화", seen2="1", source="standard", seen3="1",
                    title="T", style_ref="", go="4")
        with mock.patch.object(wizard, "SHOW", {"SFR": 1}):
            r = self.client.post("/drafts/wizard/", base)
        html = r.content.decode()
        self.assertEqual(html.count("후보 더 보기"), 1)   # 기능 분류에만
        more = html[html.index("후보 더 보기"):html.index("</details>", html.index("후보 더 보기"))]
        self.assertIn("pick-SFR-", more)
        self.assertNotIn("checked", more)
        self.assertNotIn('class="wiz-more" open', html)


class NearPreselectTests(Base):
    """처음 체크: 비교 사업 비율이 낮아도 사업명이 비슷한 사업들에 많으면 체크, 위에서 N 개 무조건 체크는 없음"""

    def setUp(self):
        super().setUp()
        for i in range(3):   # 비교 사업을 10곳으로 (연구비 관리는 2/10 = 20% → 비율만으로는 체크 안 됨)
            self.mk(f"ERP 운영 {i}", f"운영기관{i}", COMMON)
        for i in range(2):
            self.mk(f"연구행정시스템 구축 {i}", f"연구기관{i}", COMMON + [(SFR, "SFR-030", "연구비 관리")])
        self.enterContext(mock.patch.object(wizard, "NEAR_K", 2))

    def row(self, title, name="연구비 관리"):
        res = wizard.candidates("ERP", "고도화", [], [], title=title)
        return res, next(r for _, _, rows in res["groups"] for r in rows if r["name"] == name)

    def test_title_grams_skip_generic(self):
        self.assertEqual(wizard.title_grams("2027년 ERP 고도화 사업(긴급)"), set())
        self.assertEqual(wizard.title_grams("인사급여시스템 고도화"), {"인사", "사급", "급여"})

    def test_similar_names_preselect(self):
        res, r = self.row("연구행정시스템 고도화")
        self.assertEqual((res["near_n"], r["near"]), (2, 2))
        self.assertTrue(r["checked"])   # (0.2 + 2/2) / 2 = 0.6

    def test_generic_title_uses_share_only(self):
        res, r = self.row("2027년 ERP 고도화 사업")
        self.assertEqual(res["near_n"], 0)
        self.assertFalse(r["checked"])  # 비율 0.2 < 0.3, 위에서 N 개 무조건 체크 없음
        _, common = self.row("2027년 ERP 고도화 사업", "권한 관리")
        self.assertTrue(common["checked"])

    def test_wizard_title_change_resets_picks(self):
        """사업명이 바뀌면 처음 체크가 달라지므로 기준 값(sig)도 바뀜"""
        self.assertNotEqual(wizard.signature("ERP", "고도화", [], [], "가"), wizard.signature("ERP", "고도화", [], [], "나"))
