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

    def test_containment_needs_order(self):
        # 글자 조각이 다 들어 있어도 순서가 다르면 같은 이름으로 보지 않음
        self.assertLess(gaps.similarity("시스템관리", "전자문서관리시스템"), gaps.SAME)
        # 순서대로 들어 있으면 예전처럼 같은 이름
        self.assertGreaterEqual(gaps.similarity("보안지침준수", "보안관리지침준수"), gaps.SAME)

    def test_cluster_rows_order(self):
        names = ["전자문서관리시스템", "시스템관리", "보안지침준수", "보안관리지침준수"]
        rows = [{"project_id": i, "name": n, "category": "기능 요구사항", "req_id": f"SFR-00{i}", "detail": ""}
                for i, n in enumerate(names, 1)]
        groups = sorted(sorted(c["names"]) for c in gaps.cluster_rows(rows))
        self.assertEqual(groups, [["보안관리지침준수", "보안지침준수"], ["시스템관리"], ["전자문서관리시스템"]])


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
        from django.core.cache import cache
        cache.clear()   # 테스트마다 DB를 되돌려 같은 번호가 다시 쓰이므로 묶음 캐시도 비움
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

    def test_skeleton_add_from_gaps_page(self):
        """필수 골격에서 빠진 것을 기본 문구로 추가 (확인 전, 분류 안 다음 번호)"""
        self.draft.biz_type = "유지보수·운영"
        self.draft.save()
        r = self.client.get(f"/drafts/{self.draft.pk}/gaps/")
        self.assertContains(r, "유지보수·운영 필수 골격에서 빠진 것")
        self.assertContains(r, 'value="backup"')
        self.client.post(f"/drafts/{self.draft.pk}/gaps/", {"skel": "backup"})
        it = self.draft.items.get(name="백업 및 복구")
        self.assertEqual((it.category, it.assist), ("SER", "skeleton"))
        self.assertTrue(it.needs_check and it.definition and it.output)
        self.assertNotContains(self.client.get(f"/drafts/{self.draft.pk}/gaps/"), 'value="backup"')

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


def _reference_clusters(rows):
    """속도 개선 전 묶기 방식 그대로 (비교 기준). 요구사항마다 앞에서부터 모든 묶음과 비교해 처음 맞는 묶음에 넣음"""
    clusters = []
    for r in rows:
        norm = gaps.normalize(r["name"])
        if len(norm) < 2:
            continue
        for c in clusters:
            if gaps.similarity(norm, c["rep"]) >= gaps.SAME:
                break
        else:
            c = {"rep": norm, "names": {}, "projects": set(), "cats": {}, "ex": {}}
            clusters.append(c)
        c["names"][r["name"].strip()] = c["names"].get(r["name"].strip(), 0) + 1
        c["projects"].add(r["project_id"])
        cat = gaps.category_of(Requirement(category=r["category"], req_id=r["req_id"]))
        c["cats"][cat] = c["cats"].get(cat, 0) + 1
        if r["detail"] and r["project_id"] not in c["ex"]:
            c["ex"][r["project_id"]] = r["detail"].strip()[:300]
    return clusters


class FastClusterTests(SimpleTestCase):
    """빠른 묶기(색인 사용)가 예전 방식과 똑같은 묶음을 만드는지"""

    def rows(self, n=1000, seed=7):
        import random
        rnd = random.Random(seed)
        words = ["통합", "검색", "전자", "결재", "모바일", "접근", "게시판", "일정", "관리", "예산", "편성", "SSO", "연계",
                 "인사", "급여", "회계", "자산", "보안", "로그", "권한", "사용자", "알림", "통계", "보고서", "ERP", "API", "기능",
                 "시스템", "데이터", "이관", "백업", "조회", "등록", "승인", "반려", "문서", "첨부", "메일", "포털", "대시보드"]
        out = []
        for i in range(n):
            k = rnd.randint(1, 4)
            name = rnd.choice(["", " ", "  "]).join(rnd.choice(words) for _ in range(k))
            if rnd.random() < 0.1:
                name = f"{rnd.randint(1, 9)}. {name}"
            if rnd.random() < 0.1:
                name += " (모바일)"
            if rnd.random() < 0.03:
                name = rnd.choice(["가", "A", "", "  "])   # 너무 짧아 빠지는 명칭
            out.append({"project_id": rnd.randint(1, 60), "name": name, "category": rnd.choice(["기능 요구사항", "보안 요구사항", ""]),
                        "req_id": rnd.choice(["SFR-001", "SER-002", "XXX-1"]), "detail": rnd.choice(["", f"세부 {i}"])})
        return out

    def test_same_clusters_as_reference(self):
        for seed in (1, 7, 42, 99, 123):   # 예전 방식이 행 수의 제곱만큼 느려 행을 줄이고 경우를 늘림
            rows = self.rows(seed=seed)
            want, got = _reference_clusters(rows), gaps.cluster_rows(rows)
            self.assertEqual(len(got), len(want), seed)
            for a, b in zip(want, got):
                self.assertEqual((a["rep"], a["names"], a["projects"], a["cats"], a["ex"]),
                                 (b["rep"], b["names"], set(b["projects"]), b["cats"], b["ex"]), seed)


class GapCacheTests(GapTests):
    """묶기 결과는 비교 대상 사업이 같으면 캐시에서 다시 씀. '해당 없음'·초안 항목 거르기는 매번 새로"""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        super().setUp()

    def test_second_call_does_not_recluster(self):
        from unittest import mock
        first = gaps.find_gaps(self.draft)
        with mock.patch.object(gaps, "cluster_rows", side_effect=AssertionError("다시 묶으면 안 됨")):
            again = gaps.find_gaps(self.draft)
            self.draft.dismissed_gaps = [next(i["key"] for i in first["items"] if i["name"] == "통합검색")]
            self.draft.save()
            dismissed = gaps.find_gaps(self.draft)
        self.assertEqual(first, again)
        self.assertNotIn("통합검색", self.names(dismissed))
        self.assertIn("SSO연계", self.names(dismissed))

    def test_new_requirement_invalidates_cache(self):
        gaps.find_gaps(self.draft)
        self.mk("E통합포털", ["업무포털"], ["일정 관리"])        # 일정관리가 2개 사업이 됨
        self.assertEqual(self.names(gaps.find_gaps(self.draft)).get("일정관리"), 2)

    def test_requirement_edit_invalidates_cache(self):
        from .forms import RequirementEditForm
        gaps.find_gaps(self.draft)
        r = Requirement.objects.filter(name="통합 검색").first()
        form = RequirementEditForm({"req_id": r.req_id, "category": r.category, "name": "전자 결재", "definition": "",
                                    "detail": "", "output": ""}, instance=r)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertNotEqual(self.names(gaps.find_gaps(self.draft)).get("통합검색"), 3)
