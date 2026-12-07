"""누락 요구사항 점검: 명칭 묶기, 사업 수 세기, 초안 항목 제외, 화면"""
from django.test import SimpleTestCase, TestCase

from . import gaps
from .models import Document, Draft, DraftItem, Notice, Project, Requirement, Source
from .tests import StaffMixin


class NormalizeTests(SimpleTestCase):
    def test_normalize(self):
        self.assertEqual(gaps.normalize("1. 통합 검색 (모바일)"), "통합검색")
        self.assertEqual(gaps.normalize("SSO 연계"), "sso연계")

    def test_similarity(self):
        self.assertGreaterEqual(gaps.similarity(gaps.normalize("통합검색 기능"), gaps.normalize("통합 검색")), gaps.SAME)
        self.assertLess(gaps.similarity(gaps.normalize("통합검색"), gaps.normalize("전자결재")), 0.3)


class GapTests(StaffMixin, TestCase):
    def mk(self, name, fields, reqs):
        p = Project.objects.create(key=name, name=name, demand_org="OO", fields=fields, field=fields[0])
        n = Notice.objects.create(source=Source.MANUAL, notice_no=name, title=name, project=p)
        d = Document.objects.create(notice=n, file_name="r.hwp", kind=Document.Kind.RFP)
        for i, rn in enumerate(reqs):
            Requirement.objects.create(document=d, project=p, seq=i, req_id=f"SFR-{i:03d}", category="기능 요구사항",
                                       name=rn, detail=f"{rn} 세부")
        return p

    def setUp(self):
        super().setUp()
        self.mk("A그룹포털", ["업무포털"], ["통합검색", "SSO 연계", "모바일 접근", "게시판"])
        self.mk("B업무포털", ["업무포털"], ["통합 검색", "SSO연계", "게시판"])
        self.mk("C내부포털", ["업무포털"], ["통합검색 기능", "일정관리"])
        self.mk("D경영지원", ["경영지원"], ["예산편성"])
        self.draft = Draft.objects.create(title="우리 그룹포털 구축", system="업무포털", owner=self.user)
        DraftItem.objects.create(draft=self.draft, category="SFR", seq=1, name="게시판")

    def names(self, res):
        return {i["name"]: i["n_projects"] for i in res["items"]}

    def test_counts_distinct_projects_and_excludes_have(self):
        res = gaps.find_gaps(self.draft)
        self.assertEqual(res["scope"], "field")
        self.assertEqual(res["pool_n"], 3)  # 같은 분야 사업만
        got = " ".join(self.names(res))
        self.assertIn("검색", got)
        self.assertIn("SSO", got)
        self.assertNotIn("게시판", got)        # 초안에 있음
        self.assertNotIn("예산", got)          # 다른 분야 + 1곳뿐
        top = max(res["items"], key=lambda i: i["n_projects"])
        self.assertEqual(top["n_projects"], 3)  # 통합검색: 3개 사업

    def test_single_project_not_listed(self):
        self.assertNotIn("일정관리", " ".join(self.names(gaps.find_gaps(self.draft))))

    def test_widens_when_field_pool_small(self):
        d = Draft.objects.create(title="인사 시스템", system="경영지원", owner=self.user)
        res = gaps.find_gaps(d)
        self.assertEqual(res["scope"], "all")
        self.assertEqual(res["pool_n"], 4)

    def test_dismiss_and_view(self):
        r = self.client.get(f"/drafts/{self.draft.pk}/gaps/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "3</b> / 3 사업")
        key = gaps.find_gaps(self.draft)["items"][0]["key"]
        self.client.post(f"/drafts/{self.draft.pk}/gaps/", {"dismiss": key})
        self.draft.refresh_from_db()
        self.assertIn(key, self.draft.dismissed_gaps)
        self.assertNotIn(key, [i["key"] for i in gaps.find_gaps(self.draft)["items"]])

    def test_item_form_prefill(self):
        r = self.client.get(f"/drafts/{self.draft.pk}/items/new/?name=통합검색&category=SER")
        html = r.content.decode()
        self.assertIn('value="통합검색"', html)
        self.assertRegex(html, r'<option value="SER" selected')

    def test_other_users_draft_forbidden(self):
        from django.contrib.auth import get_user_model
        other = get_user_model().objects.create_user("x", password="p")
        d = Draft.objects.create(title="남의 초안", owner=other)
        self.assertEqual(self.client.get(f"/drafts/{d.pk}/gaps/").status_code, 404)
