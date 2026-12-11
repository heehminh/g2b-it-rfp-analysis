"""마법사 검증(eval_wizard): 정답으로 떼어 둔 사업이 비교 대상에 새어 들지 않는지, 맞춰 보기"""
from unittest import mock

from django.core.cache import cache
from django.test import TestCase

from . import wizard
from .management.commands import eval_wizard as ev
from .models import Document, Notice, Project, Requirement, Source

SFR, SER = "기능 요구사항", "보안 요구사항"
COMMON = [(SFR, "SFR-001", "권한 관리"), (SFR, "SFR-002", "통합 검색"), (SER, "SER-001", "개인정보 보호")]


class EvalWizardTests(TestCase):
    def mk(self, name, org, reqs):
        p = Project.objects.create(key=name, name=name, demand_org=org, fields=["ERP"], field="ERP", biz_type="고도화")
        n = Notice.objects.create(source=Source.MANUAL, notice_no=name, title=name, project=p)
        d = Document.objects.create(notice=n, file_name="r.hwp", kind=Document.Kind.RFP)
        for i, (cat, rid, rn) in enumerate(reqs):
            Requirement.objects.create(document=d, project=p, seq=i, req_id=rid, category=cat, name=rn, detail="○ 함")
        return p, d

    def setUp(self):
        cache.clear()
        self.enterContext(mock.patch.object(wizard, "MIN_BIZ_POOL", 3))
        for i in range(3):
            self.mk(f"ERP 고도화 {i}", f"기관{i}", COMMON)
        # '예산 편성'은 정답 사업과 다른 한 곳에만 → 정답을 빼면 두 곳이 안 되어 후보에서 빠져야 함
        self.mk("다른 기관 사업", "기관9", COMMON + [(SFR, "SFR-009", "예산 편성")])
        self.held, self.held_doc = self.mk("정답 사업", "우리기관", [*COMMON, (SFR, "SFR-010", "예산 편성"),
                                                                   (SFR, "SFR-011", "일반사항")])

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
        self.assertEqual(hit["예산 편성"], {"checked": False, "shown": False, "pool": False})
        self.assertTrue(all(c["in_truth"] for c in r["checked"]))
