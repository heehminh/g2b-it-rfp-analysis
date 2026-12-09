"""리뷰 3번 그룹: 회원 상태 판정, 엑셀 수식 실행 방지, 같은 내용 문서(사본) 표시 순서"""
import io
from datetime import date

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import Client, TestCase
from django.utils import timezone

from . import store
from .models import Document, Draft, DraftItem, Notice, Project, Requirement, Source
from .tests import LAYOUT_A
from .tests_members import MemberBase


class ApprovedNeverLoggedInTests(MemberBase):
    """승인만 받고 한 번도 로그인하지 않은 회원을 정지해도 '가입 승인' 목록에 다시 나오지 않음"""

    def suspend_after_approval(self):
        self.approve(self.p1)
        self.p1.refresh_from_db()
        self.assertTrue(self.p1.is_active)
        self.assertIsNone(self.p1.last_login)
        r = self.ac.post(f"/members/{self.p1.pk}/", {"action": "suspend"}, follow=True)
        self.assertContains(r, "계정을 정지했습니다")
        self.p1.refresh_from_db()
        self.assertFalse(self.p1.is_active)

    def test_not_listed_as_pending(self):
        self.suspend_after_approval()
        h = self.ac.get("/members/approvals/").content.decode()
        self.assertNotIn("newbie1", h)
        self.assertIn("newbie2", h)     # 진짜 신청자는 그대로
        self.assertIn('aria-label="승인 대기 1건"', self.ac.get("/").content.decode())

    def test_reject_cannot_delete_it(self):
        self.suspend_after_approval()
        r = self.approve(self.p1, "reject")
        self.assertContains(r, "찾지 못했습니다")
        self.assertTrue(User.objects.filter(pk=self.p1.pk).exists())

    def test_can_be_reactivated_from_member_page(self):
        self.suspend_after_approval()
        self.assertContains(self.ac.get("/members/?status=suspended"), "newbie1")
        r = self.ac.post(f"/members/{self.p1.pk}/", {"action": "activate"}, follow=True)
        self.assertContains(r, "정지를 해제했습니다")
        self.p1.refresh_from_db()
        self.assertTrue(self.p1.is_active)

    def test_existing_suspended_accounts_still_suspended(self):
        # 이전부터 있던 정지 계정(로그인 이력 있음)은 그대로 정지
        h = self.ac.get("/members/approvals/").content.decode()
        self.assertNotIn("gone1", h)


class ExportFormulaTests(TestCase):
    """엑셀로 내려받을 때 '='로 시작하는 값이 수식으로 저장되지 않음"""

    def test_values_starting_with_equals_are_text(self):
        from openpyxl import load_workbook
        u = User.objects.create_user("owner1", password="pw-test-only", last_login=timezone.now())
        c = Client()
        c.force_login(u)
        d = Draft.objects.create(title="초안", owner=u)
        DraftItem.objects.create(draft=d, seq=1, category="SFR", name="=1+1", definition='=HYPERLINK("http://x","y")',
                                 detail="=WEBSERVICE(\"http://x\")", output="보통 값")
        r = c.get(f"/drafts/{d.pk}/export.xlsx")
        ws = load_workbook(io.BytesIO(r.content)).active
        row = {ws.cell(1, i).value: ws.cell(2, i) for i in range(1, 7)}
        for cell in (ws.cell(2, 3), ws.cell(2, 4), ws.cell(2, 5)):
            self.assertEqual(cell.data_type, "s", cell.value)
        self.assertEqual(ws.cell(2, 3).value, "=1+1")      # 글자는 그대로
        self.assertEqual(row["산출정보"].value, "보통 값")


class DuplicateOrderTests(TestCase):
    """같은 사업의 같은 내용 문서는 들어온 순서와 상관없이 공고일이 가장 이른 것 하나만 원본"""

    def setUp(self):
        self.p = Project.objects.create(key="P", name="사업", demand_org="기관")

    def doc(self, no, posted, sha="same", text=LAYOUT_A):
        n = Notice.objects.create(source=Source.MANUAL, notice_no=no, title="사업", posted=posted, project=self.p)
        d = Document.objects.create(notice=n, file_name=f"{no}.hwp", kind=Document.Kind.RFP, sha256=sha, text=text)
        store.mark_duplicate(d)
        store.parse_document(d)
        d.refresh_from_db()
        return d

    def originals(self):
        return list(Document.objects.filter(notice__project=self.p, duplicate_of__isnull=True).values_list("notice__notice_no", flat=True))

    def test_in_date_order(self):
        early, late = self.doc("A", date(2026, 11, 30)), self.doc("B", date(2026, 12, 3))
        self.assertEqual(self.originals(), ["A"])
        self.assertEqual(late.duplicate_of, early)
        self.assertEqual(Requirement.objects.filter(project=self.p).count(), 2)

    def test_earlier_notice_arrives_later(self):
        late = self.doc("B", date(2026, 12, 3))
        early = self.doc("A", date(2026, 11, 30))
        late.refresh_from_db()
        self.assertEqual(self.originals(), ["A"])
        self.assertEqual(late.duplicate_of, early)
        # 요구사항은 원본 하나 기준으로 한 번만
        self.assertEqual(Requirement.objects.filter(project=self.p).count(), 2)
        self.assertFalse(late.requirements.exists())
        self.assertEqual(early.requirements.count(), 2)

    def test_three_copies_point_to_one_original(self):
        c = self.doc("C", date(2026, 12, 5))
        b = self.doc("B", date(2026, 12, 3))
        a = self.doc("A", date(2026, 11, 30))
        for d in (b, c):
            d.refresh_from_db()
            self.assertEqual(d.duplicate_of, a)
        self.assertEqual(Requirement.objects.filter(project=self.p).count(), 2)

    def test_edited_original_is_not_demoted(self):
        late = self.doc("B", date(2026, 12, 3))
        r = late.requirements.first()
        r.edited = True
        r.save()
        early = self.doc("A", date(2026, 11, 30))
        late.refresh_from_db()
        self.assertIsNone(late.duplicate_of)        # 사람이 고친 문서는 원본으로 유지
        self.assertEqual(early.duplicate_of, late)
        self.assertTrue(Requirement.objects.filter(pk=r.pk).exists())

    def test_different_content_not_touched(self):
        self.doc("B", date(2026, 12, 3))
        self.doc("A", date(2026, 11, 30), sha="other")
        self.assertEqual(sorted(self.originals()), ["A", "B"])

    def test_fix_duplicates_command_repairs_existing_data(self):
        # 예전 방식으로 둘 다 원본이 된 상태를 만듦
        late = self.doc("B", date(2026, 12, 3))
        n = Notice.objects.create(source=Source.MANUAL, notice_no="A", title="사업", posted=date(2026, 11, 30), project=self.p)
        early = Document.objects.create(notice=n, file_name="A.hwp", kind=Document.Kind.RFP, sha256="same", text=LAYOUT_A)
        store.parse_document(early)
        self.assertEqual(Requirement.objects.filter(project=self.p).count(), 4)
        out = io.StringIO()
        call_command("fix_duplicates", stdout=out)
        late.refresh_from_db()
        self.assertEqual(late.duplicate_of, early)
        self.assertEqual(Requirement.objects.filter(project=self.p).count(), 2)
        self.assertIn("1", out.getvalue())
        out = io.StringIO()
        call_command("fix_duplicates", stdout=out)     # 두 번 돌려도 그대로
        self.assertEqual(Requirement.objects.filter(project=self.p).count(), 2)
