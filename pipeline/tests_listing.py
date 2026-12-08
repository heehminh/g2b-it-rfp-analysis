"""목록 화면: 페이지 나누기·정렬"""
import re
from datetime import date

from django.test import TestCase

from .models import Document, Notice, Project, Requirement, Source
from .tests import StaffMixin


class ProjectListTests(StaffMixin, TestCase):
    def setUp(self):
        super().setUp()
        for i in range(1, 46):  # 45개 사업: 금액은 일부 비움
            p = Project.objects.create(key=f"k{i}", name=f"사업{i:02d}", demand_org="OO기관",
                                       first_seen=date(2025, 1, 1 + i % 28), amount=None if i % 5 == 0 else i * 1000)
            Notice.objects.create(source=Source.MANUAL, notice_no=f"N{i}", title=p.name, project=p)
        p = Project.objects.get(name="사업07")
        d = Document.objects.create(notice=p.notices.get(), file_name="rfp.hwp", kind=Document.Kind.RFP)
        for j in range(3):
            Requirement.objects.create(document=d, project=p, seq=j, req_id=f"SFR-00{j}", name=f"요구{j}")

    def names(self, r):
        return re.findall(r">(사업\d\d)</a>", r.content.decode())

    def test_row_numbers_continue_across_pages(self):
        def nums(r):
            return [int(x.replace(",", "")) for x in re.findall(r'<td class="num muted">([0-9,]+)</td>', r.content.decode())]
        self.assertEqual(nums(self.client.get("/projects/?has_reqs=0&per=20&sort=name")), list(range(1, 21)))
        self.assertEqual(nums(self.client.get("/projects/?has_reqs=0&per=20&sort=name&page=3")), list(range(41, 46)))
        self.assertIn(">번호<", self.client.get("/projects/?has_reqs=0").content.decode())

    def test_pager_split_top_summary_bottom_navigation(self):
        html = self.client.get("/projects/?has_reqs=0&per=20&sort=name&page=2").content.decode()
        self.assertEqual(html.count('class="pager pager-top"'), 1)
        self.assertEqual(html.count('class="pager pager-bottom"'), 1)
        self.assertLess(html.index("pager-top"), html.index('class="list"'))
        self.assertGreater(html.index("pager-bottom"), html.index('class="list"'))
        top = html[html.index("pager-top"):html.index('class="list"')]
        self.assertIn("<b>21–40</b>번", top)          # 지금 몇 번째 글을 보는지
        self.assertNotIn("page=3", top)        # 페이지 이동은 위에 없음
        self.assertIn("page=3", html[html.index("pager-bottom"):])

    def test_pages_and_per(self):
        r = self.client.get("/projects/?has_reqs=0&per=20&sort=name")
        self.assertEqual(len(self.names(r)), 20)
        html = r.content.decode()
        self.assertIn("전체 <b>45</b>건", html)
        self.assertIn('aria-current="page">1<', html)
        self.assertIn("page=3", html)  # 마지막 페이지 링크
        self.assertIn('name="per" value="20"', html)  # 이동 폼이 조건을 유지
        r = self.client.get("/projects/?has_reqs=0&per=20&sort=name&page=3")
        self.assertEqual(self.names(r), ["사업41", "사업42", "사업43", "사업44", "사업45"])
        r = self.client.get("/projects/?has_reqs=0&per=999")  # 정해진 크기가 아니면 기본값
        self.assertEqual(len(self.names(r)), 45)

    def test_sort_and_toggle(self):
        r = self.client.get("/projects/?has_reqs=0&sort=-amount&per=100")
        names = self.names(r)
        self.assertEqual(names[:2], ["사업44", "사업43"])
        self.assertEqual(set(names[-9:]), {f"사업{i:02d}" for i in range(5, 46, 5)})  # 금액 없는 사업은 뒤로
        html = r.content.decode()
        self.assertIn('href="?has_reqs=0&amp;sort=amount&amp;per=100">금액(원) ▼', html)  # 한 번 더 누르면 반대로
        r = self.client.get("/projects/?has_reqs=0&sort=-reqs")
        self.assertEqual(self.names(r)[0], "사업07")
        r = self.client.get("/projects/?has_reqs=0&sort=bogus")  # 모르는 정렬은 기본값
        self.assertEqual(r.status_code, 200)

    def test_search_keeps_conditions_and_has_reqs(self):
        r = self.client.get("/projects/?has_reqs=0&q=사업0&sort=name&page=1")
        html = r.content.decode()
        self.assertIn("전체 <b>9</b>건", html)
        self.assertIn("q=%EC%82%AC%EC%97%850", html)  # 정렬 링크에 검색어 유지
        r = self.client.get("/projects/?has_reqs=1")
        self.assertEqual(self.names(r), ["사업07"])
        self.assertContains(r, '<td class="num">3</td>')

    def test_has_reqs_is_default_and_can_be_turned_off(self):
        r = self.client.get("/projects/")                      # 아무 조건 없이 열면 요구사항 있는 사업만
        self.assertEqual(self.names(r), ["사업07"])
        self.assertRegex(r.content.decode(), r'name="has_reqs" value="1" checked')
        r = self.client.get("/projects/?has_reqs=0&per=100")   # 체크를 풀면 전체
        self.assertEqual(len(self.names(r)), 45)
        self.assertNotRegex(r.content.decode(), r'name="has_reqs" value="1" checked')
        self.assertContains(self.client.get("/projects/?q=없는사업"), "“요구사항 있는 사업만”을 해제")


class SearchSortTests(StaffMixin, TestCase):
    def test_requirement_sort(self):
        p = Project.objects.create(key="k", name="사업", first_seen=date(2025, 1, 1))
        n = Notice.objects.create(source=Source.MANUAL, notice_no="N1", title="사업", project=p)
        d = Document.objects.create(notice=n, file_name="rfp.hwp", kind=Document.Kind.RFP)
        for i, rid in enumerate(["SFR-003", "SFR-001", "SFR-002"]):
            Requirement.objects.create(document=d, project=p, seq=i, req_id=rid, name=f"결재 {rid}")
        r = self.client.get("/search/?q=결재&mode=req&sort=req_id")
        ids = re.findall(r'<td class="id">(SFR-\d+)</td>', r.content.decode())
        self.assertEqual(ids, ["SFR-001", "SFR-002", "SFR-003"])
        r = self.client.get("/search/?q=결재&mode=req&sort=-req_id")
        ids = re.findall(r'<td class="id">(SFR-\d+)</td>', r.content.decode())
        self.assertEqual(ids, ["SFR-003", "SFR-002", "SFR-001"])
        self.assertContains(r, "전체 <b>3</b>건")


class RelevantProjectsTests(StaffMixin, TestCase):
    """사업 목록·홈은 우리 분야 사업만 (기타로 분류된 사업은 '전체 보기'에서만)"""
    def setUp(self):
        super().setUp()
        Project.objects.create(key="a", name="그룹포털 구축", field="업무포털", fields=["업무포털"], rule_version="0.1")
        Project.objects.create(key="b", name="청소 용역성 정보화", field="기타", fields=["기타"], rule_version="0.1")
        Project.objects.create(key="c", name="직접 등록한 사업")  # 아직 분류 전

    def test_hides_other(self):
        html = self.client.get("/projects/?has_reqs=0").content.decode()
        self.assertIn("그룹포털 구축", html)
        self.assertIn("직접 등록한 사업", html)
        self.assertNotIn("청소 용역성 정보화", html)

    def test_show_all(self):
        self.assertIn("청소 용역성 정보화", self.client.get("/projects/?all=1&has_reqs=0").content.decode())

    def test_home_counts_and_recent(self):
        html = self.client.get("/").content.decode()
        self.assertNotIn("청소 용역성 정보화", html)
        self.assertRegex(html, r"사업<b>2</b>")


class SourceLinkTests(TestCase):
    def test_original_notice_link_shown_with_requirements(self):
        from django.contrib.auth import get_user_model
        from django.urls import reverse
        from .models import Document, Notice, Project, Requirement
        u = get_user_model().objects.create_user("lk1", password="pw-Test-12345", is_active=True)
        self.client.force_login(u)
        p = Project.objects.create(key="k", name="링크 시험 사업", org="OO")
        n = Notice.objects.create(source="g2b_bid", notice_no="R1", title="링크 시험 사업", project=p,
                                  detail_url="https://example.invalid/notice/R1")
        d = Document.objects.create(notice=n, file_name="rfp.hwp", kind="rfp", path="x", text="본문", parsed=True)
        Requirement.objects.create(document=d, project=p, seq=1, req_id="SFR-001", name="로그인", detail="· 내용")
        page = self.client.get(reverse("pipeline:project_detail", args=[p.pk])).content.decode()
        self.assertGreaterEqual(page.count("https://example.invalid/notice/R1"), 3)   # 머리말 + 공고표 + 요구사항
        found = self.client.get(reverse("pipeline:search"), {"q": "로그인", "mode": "req"}).content.decode()
        self.assertIn("https://example.invalid/notice/R1", found)


class ProjectListSourceLinkTests(TestCase):
    def test_list_shows_latest_notice_link(self):
        from datetime import date
        from django.contrib.auth import get_user_model
        from .models import Notice, Project
        u = get_user_model().objects.create_user("lk", password="pw")
        p = Project.objects.create(key="k", name="링크 사업", field="ERP", fields=["ERP"], rule_version="0.1")
        Notice.objects.create(source="g2b", notice_no="1", title="t", project=p, posted=date(2026, 1, 1),
                              detail_url="https://www.g2b.go.kr/old")
        Notice.objects.create(source="g2b", notice_no="2", title="t", project=p, posted=date(2026, 2, 1),
                              detail_url="https://www.g2b.go.kr/new")
        Project.objects.create(key="k2", name="링크 없는 사업", field="ERP", fields=["ERP"], rule_version="0.1")
        self.client.force_login(u)
        r = self.client.get("/projects/?has_reqs=0")
        self.assertContains(r, 'href="https://www.g2b.go.kr/new"')
        self.assertNotContains(r, "g2b.go.kr/old")
