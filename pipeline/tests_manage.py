"""직접 만든 관리 화면: 회원 상세(정지·관리자 지정·비밀번호·사번 수정), 태그 검수, 실행 기록, 사업·요구사항 수정"""
from datetime import date

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from .models import Document, Draft, Notice, Project, Requirement, Run, Source, Tag


def make_user(name, **kw):
    kw.setdefault("last_login", timezone.now())
    return User.objects.create_user(name, password="pw-test-only", **kw)


def client_for(user):
    c = Client()
    c.force_login(user)
    return c


class ManageBase(TestCase):
    def setUp(self):
        self.root = make_user("root1", is_staff=True, is_superuser=True, first_name="전산팀 최고")
        self.staff = make_user("staff1", is_staff=True, first_name="관리팀 김관리")
        self.worker = make_user("230001", first_name="경영지원팀 이일반")
        self.rc, self.sc, self.wc = client_for(self.root), client_for(self.staff), client_for(self.worker)

    def act(self, client, target, action, **data):
        return client.post(f"/members/{target.pk}/", {"action": action, **data}, follow=True)


class AccessTests(ManageBase):
    def test_everything_is_staff_only(self):
        p = Project.objects.create(key="k", name="사업")
        urls = ["/members/", f"/members/{self.worker.pk}/", "/manage/tags/", "/manage/runs/", f"/projects/{p.pk}/edit/"]
        for url in urls:
            self.assertEqual(self.wc.get(url).status_code, 403, url)
            r = Client().get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn("/accounts/login/", r["Location"])
        for url in (f"/members/{self.worker.pk}/", "/manage/tags/"):
            self.assertEqual(self.wc.post(url, {"action": "suspend"}).status_code, 403, url)

    def test_staff_can_open_every_page(self):
        """관리자 계정으로 주요 화면을 모두 열어 본다 (사라진 /admin/ 링크가 남아 있으면 여기서 500)"""
        p = Project.objects.create(key="k", name="사업", first_seen=date(2026, 1, 1))
        n = Notice.objects.create(source=Source.MANUAL, notice_no="N1", title="공고", project=p)
        d = Document.objects.create(notice=n, file_name="rfp.hwp", kind=Document.Kind.RFP)
        r = Requirement.objects.create(document=d, project=p, seq=1, req_id="SFR-001", name="결재", detail="· 가")
        Draft.objects.create(owner=self.staff, title="초안")
        urls = ["/", "/search/", "/projects/", f"/projects/{p.pk}/", "/drafts/", "/me/", "/members/", "/members/approvals/",
                f"/members/{self.worker.pk}/", "/manage/tags/", "/manage/runs/", "/manage/runs/?kind=daily",
                f"/projects/{p.pk}/edit/", f"/requirements/{r.pk}/edit/"]
        for url in urls:
            resp = self.sc.get(url)
            self.assertEqual(resp.status_code, 200, url)
            self.assertNotIn("/admin/", resp.content.decode(), url)


class MemberDetailTests(ManageBase):
    def test_suspend_and_activate(self):
        r = self.act(self.sc, self.worker, "suspend")
        self.assertContains(r, "정지했습니다")
        self.worker.refresh_from_db()
        self.assertFalse(self.worker.is_active)
        self.assertEqual(self.wc.get("/").status_code, 302)  # 접속 중이어도 바로 로그인 화면으로
        self.assertContains(self.act(self.sc, self.worker, "activate"), "정지를 풀었습니다")
        self.worker.refresh_from_db()
        self.assertTrue(self.worker.is_active)

    def test_cannot_suspend_or_demote_self(self):
        self.act(self.sc, self.staff, "suspend")
        self.act(self.rc, self.root, "revoke_staff")
        self.staff.refresh_from_db()
        self.root.refresh_from_db()
        self.assertTrue(self.staff.is_active)
        self.assertTrue(self.root.is_staff)
        self.assertNotIn("계정 정지", self.sc.get(f"/members/{self.staff.pk}/").content.decode())
        self.assertIn("내 계정은 정지할 수 없습니다", self.sc.get(f"/members/{self.staff.pk}/").content.decode())

    def test_superuser_account_only_changed_by_superuser(self):
        for action, extra in (("suspend", {}), ("info", {"username": "x", "first_name": "y"}),
                              ("password", {"new_password1": "새-비밀번호-48271", "new_password2": "새-비밀번호-48271"})):
            self.act(self.sc, self.root, action, **extra)
        self.root.refresh_from_db()
        self.assertTrue(self.root.is_active)
        self.assertEqual(self.root.username, "root1")
        self.assertTrue(self.root.check_password("pw-test-only"))

    def test_only_superuser_grants_and_revokes_staff(self):
        self.act(self.sc, self.worker, "grant_staff")  # 일반 관리자는 못 줌
        self.worker.refresh_from_db()
        self.assertFalse(self.worker.is_staff)
        self.assertContains(self.act(self.rc, self.worker, "grant_staff"), "관리자로 지정했습니다")
        self.worker.refresh_from_db()
        self.assertTrue(self.worker.is_staff)
        self.act(self.sc, self.worker, "revoke_staff")  # 일반 관리자는 못 뺌
        self.worker.refresh_from_db()
        self.assertTrue(self.worker.is_staff)
        self.act(self.rc, self.worker, "revoke_staff")
        self.worker.refresh_from_db()
        self.assertFalse(self.worker.is_staff)

    def test_edit_info_and_employee_number(self):
        r = self.act(self.sc, self.worker, "info", username="239999", first_name="기획팀 박새이름", email="a@example.com")
        self.assertContains(r, "회원 정보를 저장했습니다")
        self.worker.refresh_from_db()
        self.assertEqual((self.worker.username, self.worker.first_name), ("239999", "기획팀 박새이름"))
        self.assertTrue(Client().login(username="239999", password="pw-test-only"))
        self.assertFalse(Client().login(username="230001", password="pw-test-only"))

    def test_employee_number_must_be_unique_and_valid(self):
        r = self.act(self.sc, self.worker, "info", username="staff1", first_name="이름")
        self.assertEqual(r.status_code, 400)
        self.assertContains(r, "aria-invalid", status_code=400)
        self.act(self.sc, self.worker, "info", username="공 백 있음", first_name="이름")
        self.act(self.sc, self.worker, "info", username="", first_name="이름")
        self.act(self.sc, self.worker, "info", username="230002", first_name="")  # 이름·부서 필수
        self.worker.refresh_from_db()
        self.assertEqual((self.worker.username, self.worker.first_name), ("230001", "경영지원팀 이일반"))

    def test_set_password_validates_and_never_echoes_it(self):
        bad = self.act(self.sc, self.worker, "password", new_password1="12345678", new_password2="12345678")
        self.assertEqual(bad.status_code, 400)  # 너무 쉬운 비밀번호
        self.worker.refresh_from_db()
        self.assertTrue(self.worker.check_password("pw-test-only"))
        pw = "새-비밀번호-48271"
        r = self.act(self.sc, self.worker, "password", new_password1=pw, new_password2=pw)
        self.assertContains(r, "비밀번호를 바꿨습니다")
        self.assertNotContains(r, pw)
        self.worker.refresh_from_db()
        self.assertTrue(self.worker.check_password(pw))

    def test_cannot_set_own_password_here(self):
        self.act(self.sc, self.staff, "password", new_password1="새-비밀번호-48271", new_password2="새-비밀번호-48271")
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.check_password("pw-test-only"))

    def test_pending_accounts_are_not_suspendable_here(self):
        p = make_user("newbie", is_active=False, last_login=None)
        self.act(self.sc, p, "activate")  # 승인은 '가입 승인'에서만
        p.refresh_from_db()
        self.assertFalse(p.is_active)
        self.assertContains(self.sc.get(f"/members/{p.pk}/"), "가입 승인")

    def test_no_delete_for_real_accounts(self):
        Draft.objects.create(owner=self.worker, title="소중한 초안")
        self.act(self.sc, self.worker, "delete")
        self.assertTrue(User.objects.filter(pk=self.worker.pk).exists())
        self.assertTrue(Draft.objects.filter(title="소중한 초안").exists())


class TagReviewTests(ManageBase):
    def setUp(self):
        super().setUp()
        p = Project.objects.create(key="k", name="사업")
        n = Notice.objects.create(source=Source.MANUAL, notice_no="N1", title="공고", project=p)
        d = Document.objects.create(notice=n, file_name="rfp.hwp", kind=Document.Kind.RFP)
        self.req = Requirement.objects.create(document=d, project=p, seq=1, req_id="SFR-001", name="전자결재")
        self.t1 = Tag.objects.create(requirement=self.req, name="전자결재", rule_version="0.1")
        self.t2 = Tag.objects.create(requirement=self.req, name="모바일", rule_version="0.1", reviewed=True)

    def save(self, tag, **kw):
        return self.sc.post("/manage/tags/", {"action": "save", "tag": tag.pk, "back": "reviewed=no", **kw}, follow=True)

    def test_filters(self):
        h = self.sc.get("/manage/tags/?reviewed=no").content.decode()
        self.assertIn('value="전자결재"', h)
        self.assertNotIn('value="모바일"', h)
        h = self.sc.get("/manage/tags/?reviewed=yes").content.decode()
        self.assertIn('value="모바일"', h)
        self.assertNotIn('value="전자결재"', h)
        self.assertIn('value="모바일"', self.sc.get("/manage/tags/?q=모바").content.decode())
        self.assertNotIn('value="전자결재"', self.sc.get("/manage/tags/?version=9.9").content.decode())

    def test_rename_and_review(self):
        r = self.save(self.t1, name="전자 결재", reviewed="1")
        self.assertContains(r, "태그를 저장했습니다")
        self.t1.refresh_from_db()
        self.assertEqual((self.t1.name, self.t1.reviewed, self.t1.method), ("전자 결재", True, "manual"))

    def test_unchecked_means_not_reviewed(self):
        self.save(self.t2, name="모바일")  # 체크 해제 상태로 저장
        self.t2.refresh_from_db()
        self.assertFalse(self.t2.reviewed)
        self.assertEqual(self.t2.method, "rule")  # 이름을 안 바꿨으면 방식은 그대로

    def test_duplicate_name_is_a_message_not_a_500(self):
        r = self.save(self.t1, name="모바일", reviewed="1")  # 같은 요구사항에 이미 있는 이름
        self.assertContains(r, "이미 있어 바꾸지 못했습니다")
        self.t1.refresh_from_db()
        self.assertEqual(self.t1.name, "전자결재")

    def test_empty_name_rejected_and_missing_tag(self):
        self.assertContains(self.save(self.t1, name="  "), "1~100자")
        r = self.sc.post("/manage/tags/", {"action": "save", "tag": 99999, "name": "x"}, follow=True)
        self.assertContains(r, "태그를 찾지 못했습니다")

    def test_review_whole_page(self):
        r = self.sc.post("/manage/tags/", {"action": "review_page", "ids": [self.t1.pk, "x"], "back": ""}, follow=True)
        self.assertContains(r, "1개를 검수 완료")
        self.t1.refresh_from_db()
        self.assertTrue(self.t1.reviewed)

    def test_redirect_keeps_filters_and_cannot_leave_site(self):
        r = self.sc.post("/manage/tags/", {"action": "review_page", "ids": [], "back": "reviewed=no&page=2"})
        self.assertEqual(r["Location"], "/manage/tags/?reviewed=no&page=2")
        r = self.sc.post("/manage/tags/", {"action": "review_page", "ids": [], "back": "//evil.example.com"})
        self.assertTrue(r["Location"].startswith("/manage/tags/"))


class RunTests(ManageBase):
    def test_filter_and_show_counts(self):
        Run.objects.create(kind="daily", source="g2b_bid", status="ok", counts={"신규": 7})
        Run.objects.create(kind="backfill", status="fail", message="한도 초과")
        h = self.sc.get("/manage/runs/?kind=daily").content.decode()
        self.assertIn("신규 7", h)
        self.assertNotIn("한도 초과", h)
        self.assertIn("한도 초과", self.sc.get("/manage/runs/?status=fail").content.decode())
        self.assertIn("신규 7", self.sc.get("/manage/runs/?status=<x>&source=nope").content.decode())  # 모르는 값은 무시

    def test_read_only(self):
        r = Run.objects.create(kind="daily", status="ok")
        self.sc.post("/manage/runs/", {"status": "fail"})
        r.refresh_from_db()
        self.assertEqual(r.status, "ok")


class ProjectRequirementEditTests(ManageBase):
    def setUp(self):
        super().setUp()
        self.p = Project.objects.create(key="k1", name="원래 사업명", org="OO공사", field="업무포털", fields=["업무포털"])
        n = Notice.objects.create(source=Source.MANUAL, notice_no="N1", title="공고", project=self.p)
        d = Document.objects.create(notice=n, file_name="rfp.hwp", kind=Document.Kind.RFP)
        self.req = Requirement.objects.create(document=d, project=self.p, seq=1, req_id="SFR-001", name="결재", detail="· 가\n· 나")
        Tag.objects.create(requirement=self.req, name="전자결재")

    def test_edit_project(self):
        r = self.sc.post(f"/projects/{self.p.pk}/edit/", {
            "name": "바뀐 사업명", "org": "OO공사", "demand_org": "경영지원처", "amount": "1500000", "first_seen": "2026-03-01",
            "field": "ERP", "fields_text": "경영지원, 업무포털", "biz_type": "구축", "org_type": "공기업", "note": "검토함"}, follow=True)
        self.assertContains(r, "사업 정보를 저장했습니다")
        self.p.refresh_from_db()
        self.assertEqual((self.p.name, self.p.amount, self.p.field), ("바뀐 사업명", 1500000, "ERP"))
        self.assertEqual(self.p.fields, ["ERP", "경영지원", "업무포털"])  # 주 분야가 앞에
        self.assertEqual(self.p.key, "k1")  # 묶음 키는 그대로

    def test_project_key_cannot_be_posted(self):
        self.sc.post(f"/projects/{self.p.pk}/edit/", {"name": "x", "key": "해킹", "field": ""})
        self.p.refresh_from_db()
        self.assertEqual(self.p.key, "k1")

    def test_project_page_shows_staff_buttons_only_to_staff(self):
        h = self.sc.get(f"/projects/{self.p.pk}/").content.decode()
        self.assertIn(f"/projects/{self.p.pk}/edit/", h)
        self.assertIn(f"/requirements/{self.req.pk}/edit/", h)
        h = self.wc.get(f"/projects/{self.p.pk}/").content.decode()
        self.assertNotIn("/edit/", h)

    def test_edit_requirement_recounts_items(self):
        r = self.sc.post(f"/requirements/{self.req.pk}/edit/", {
            "req_id": "SFR-001", "category": "SFR", "name": "결재 상신", "definition": "정의", "output": "",
            "detail": "· 하나\n· 둘\n· 셋"}, follow=True)
        self.assertContains(r, "요구사항을 저장했습니다")
        self.req.refresh_from_db()
        self.assertEqual((self.req.name, self.req.detail_count), ("결재 상신", 3))

    def test_delete_requirement_with_tags(self):
        self.assertEqual(self.wc.post(f"/requirements/{self.req.pk}/delete/").status_code, 403)
        self.assertEqual(self.sc.get(f"/requirements/{self.req.pk}/delete/").status_code, 405)  # 주소만 열어서는 안 지워짐
        r = self.sc.post(f"/requirements/{self.req.pk}/delete/", follow=True)
        self.assertContains(r, "SFR-001 요구사항을 지웠습니다")
        self.assertFalse(Requirement.objects.filter(pk=self.req.pk).exists())
        self.assertEqual(Tag.objects.count(), 0)
