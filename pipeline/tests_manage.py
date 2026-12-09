"""직접 만든 관리 화면: 회원 상세(정지·관리자 지정·비밀번호·사번 수정), 태그 검수, 실행 기록, 사업·요구사항 수정"""
import io
import re
from datetime import date

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from .models import Document, Draft, DraftMember, Notice, Profile, Project, Requirement, Run, Source, Tag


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
        self.assertContains(self.act(self.sc, self.worker, "activate"), "정지를 해제했습니다")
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
        self.assertContains(r, "비밀번호를 변경했습니다")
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
        self.assertContains(r, "이미 있어 변경하지 못했습니다")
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
        self.assertContains(r, "SFR-001 요구사항을 삭제했습니다")
        self.assertFalse(Requirement.objects.filter(pk=self.req.pk).exists())
        self.assertEqual(Tag.objects.count(), 0)


class SuspendTransferTests(ManageBase):
    """정지할 때 쓴 초안을 넘기게 하고(같은 부서가 먼저, 다른 부서도 가능), 안 넘기면 정지를 막는다"""

    def setUp(self):
        super().setUp()
        Profile.objects.create(user=self.worker, department="경영지원팀")
        self.mate = make_user("230002", first_name="이동료")
        Profile.objects.create(user=self.mate, department="경영지원팀")
        self.other = make_user("230003", first_name="박타부서")
        Profile.objects.create(user=self.other, department="전산팀")
        self.gone = make_user("230004", first_name="정지됨", is_active=False)   # 이미 정지된 같은 부서 사람
        Profile.objects.create(user=self.gone, department="경영지원팀")
        self.d1 = Draft.objects.create(owner=self.worker, title="초안1")
        self.d2 = Draft.objects.create(owner=self.worker, title="초안2")

    def active(self, u):
        u.refresh_from_db()
        return u.is_active

    def options(self):
        html = self.sc.get(f"/members/{self.worker.pk}/").content.decode()
        return re.findall(r'name="transfer_to" value="([^"]*)"', html)

    def test_same_department_first_then_other_departments(self):
        opts = self.options()
        tags = [o.split("]")[0] + "]" for o in opts]
        self.assertEqual(tags[0], "[같은 부서]")
        self.assertIn("(230002)", opts[0])
        self.assertIn("[다른 부서] 전산팀 박타부서(230003)", opts)        # 다른 부서도 회원이면 뜸
        self.assertLess(tags.index("[다른 부서]"), len(tags))
        self.assertEqual(tags, sorted(tags, key=lambda t: t != "[같은 부서]"))   # 같은 부서가 전부 앞
        self.assertFalse(any("(230004)" in o for o in opts))              # 정지된 계정은 없음
        self.assertFalse(any("(230001)" in o for o in opts))              # 본인은 없음

    def test_dialog_has_groups_search_and_hidden_until_clicked(self):
        html = self.sc.get(f"/members/{self.worker.pk}/").content.decode()
        self.assertIn('<dialog id="suspend-dialog"', html)                # 누르면 팝업으로 뜸
        self.assertIn('id="suspend-open"', html)
        self.assertEqual(html.count('id="tr-search"'), 1)                 # 검색 칸
        self.assertLess(html.index("같은 부서 · 경영지원팀"), html.index("다른 부서</div>"))
        self.assertNotIn('list="transfer-list"', html)                    # 작은 datalist 입력은 더 안 씀

    def test_dialog_without_drafts_has_no_picker(self):
        Draft.objects.filter(owner=self.worker).delete()
        html = self.sc.get(f"/members/{self.worker.pk}/").content.decode()
        self.assertIn("쓴 초안이 없어 이관할 것이 없습니다", html)
        self.assertNotIn('name="transfer_to"', html)

    def test_blocked_without_transfer_target(self):
        r = self.act(self.sc, self.worker, "suspend")
        self.assertContains(r, "이관받을 사람을 골라야")
        self.assertTrue(self.active(self.worker))
        self.assertEqual(Draft.objects.filter(owner=self.worker).count(), 2)

    def test_blocked_for_inactive_self_or_garbage(self):
        for v in ("230004", "230001", "99999", "abc", "", "(230004)", "[같은 부서] 경영지원팀 정지됨(230004)"):
            self.act(self.sc, self.worker, "suspend", transfer_to=v)
            self.assertTrue(self.active(self.worker), v)
        self.assertEqual(Draft.objects.filter(owner=self.worker).count(), 2)

    def test_transfer_by_picked_text_moves_all_drafts_then_suspends(self):
        DraftMember.objects.create(draft=self.d1, user=self.mate)   # 받는 사람이 이미 공유받은 초안
        r = self.act(self.sc, self.worker, "suspend", transfer_to=self.options()[0])
        self.assertContains(r, "초안 2개")
        self.assertNotContains(r, "(다른 부서입니다.)")
        self.assertFalse(self.active(self.worker))
        self.assertEqual(set(Draft.objects.filter(owner=self.mate).values_list("pk", flat=True)), {self.d1.pk, self.d2.pk})
        self.assertFalse(Draft.objects.filter(owner=self.worker).exists())
        self.assertFalse(DraftMember.objects.filter(draft=self.d1, user=self.mate).exists())   # 작성자와 중복 안 됨

    def test_other_department_member_can_receive(self):
        r = self.act(self.sc, self.worker, "suspend", transfer_to="230003")   # 사번만 입력해도 됨
        self.assertContains(r, "(다른 부서입니다.)")
        self.assertFalse(self.active(self.worker))
        self.assertEqual(Draft.objects.filter(owner=self.other).count(), 2)

    def test_admin_can_be_picked_explicitly(self):
        self.act(self.sc, self.worker, "suspend", transfer_to="staff1")
        self.assertFalse(self.active(self.worker))
        self.assertEqual(Draft.objects.filter(owner=self.staff).count(), 2)

    def test_no_department_lists_everyone_without_tags_but_still_must_choose(self):
        Profile.objects.filter(user=self.worker).update(department="")
        opts = self.options()
        self.assertTrue(opts and not any(o.startswith("[") for o in opts))
        self.act(self.sc, self.worker, "suspend")
        self.assertTrue(self.active(self.worker))
        self.act(self.sc, self.worker, "suspend", transfer_to="230002")
        self.assertFalse(self.active(self.worker))

    def test_no_drafts_needs_no_transfer(self):
        Draft.objects.filter(owner=self.worker).delete()
        self.act(self.sc, self.worker, "suspend")
        self.assertFalse(self.active(self.worker))

    def test_activate_does_not_ask_for_transfer(self):
        self.act(self.sc, self.worker, "suspend", transfer_to=self.mate.get_username())
        self.act(self.sc, self.worker, "activate")
        self.assertTrue(self.active(self.worker))


class ManualEditProtectionTests(ManageBase):
    """관리자가 화면에서 고친 내용은 자동 수집·다시 파싱이 덮어쓰거나 지우지 않는다"""

    def setUp(self):
        super().setUp()
        from .tests import LAYOUT_A
        self.layout = LAYOUT_A
        self.p = Project.objects.create(key="k1", name="원래 사업명", org="OO공사", amount=100)
        self.n = Notice.objects.create(source=Source.MANUAL, notice_no="N1", title="원래 사업명", org="OO공사",
                                       posted=date(2026, 1, 10), amount=100, project=self.p)

    def edit_project(self, **changes):
        data = {"name": self.p.name, "org": self.p.org, "demand_org": self.p.demand_org, "amount": self.p.amount or "",
                "first_seen": self.p.first_seen.isoformat() if self.p.first_seen else "", "field": self.p.field,
                "fields_text": "", "biz_type": self.p.biz_type, "org_type": self.p.org_type, "note": self.p.note}
        data.update(changes)
        self.sc.post(f"/projects/{self.p.pk}/edit/", data)
        self.p.refresh_from_db()

    def test_edited_project_fields_survive_recollection(self):
        from . import store
        self.edit_project(name="고친 사업명", amount=5000)
        self.assertEqual(sorted(self.p.manual_fields), ["amount", "name"])
        later = Notice.objects.create(source=Source.MANUAL, notice_no="N2", title="재공고 사업명", org="△△공사",
                                      posted=date(2026, 2, 1), amount=999, project=self.p)
        store.assign_project(later)            # 매일 수집이 같은 사업에 새 공고(재공고)를 묶음
        store.assign_project(self.n)           # 이미 받은 공고를 다시 받음
        self.p.refresh_from_db()
        self.assertEqual((self.p.name, self.p.amount), ("고친 사업명", 5000))   # 고친 칸은 그대로
        self.assertEqual(self.p.org, "△△공사")                              # 고치지 않은 칸은 최근 공고로 갱신
        self.assertEqual(self.p.first_seen, date(2026, 1, 10))

    def test_unedited_project_still_refreshes(self):
        from . import store
        later = Notice.objects.create(source=Source.MANUAL, notice_no="N2", title="변경된 사업명",
                                      posted=date(2026, 2, 1), amount=999, project=self.p)
        store.assign_project(later)
        self.p.refresh_from_db()
        self.assertEqual((self.p.name, self.p.amount, self.p.manual_fields), ("변경된 사업명", 999, []))

    def rfp(self, **kw):
        from . import store
        d = Document.objects.create(notice=self.n, file_name="rfp.hwp", kind=Document.Kind.RFP, text=self.layout, **kw)
        store.parse_document(d)
        return d

    def test_reparse_keeps_edited_requirement(self):
        from . import store
        d = self.rfp()
        req = d.requirements.get(req_id="SFR-001")
        self.sc.post(f"/requirements/{req.pk}/edit/", {"req_id": "SFR-001", "category": "기능 요구사항",
                                                        "name": "고친 명칭", "definition": "", "detail": "· 가", "output": ""})
        req.refresh_from_db()
        self.assertTrue(req.edited)
        self.assertIsNone(store.parse_document(d, force=True))            # 고친 것이 있으면 건너뜀
        self.assertEqual(Requirement.objects.get(pk=req.pk).name, "고친 명칭")
        self.assertEqual(d.requirements.count(), 2)
        self.assertEqual(store.parse_document(d, force=True, discard_edits=True), 2)   # 명시하면 새로 파싱
        self.assertEqual(d.requirements.get(req_id="SFR-001").name, "예산 편성")

    def test_reparse_keeps_reviewed_or_manual_tags(self):
        from . import store
        for kw in ({"reviewed": True}, {"method": Tag.Method.MANUAL}):
            Document.objects.all().delete()
            d = self.rfp()
            Tag.objects.create(requirement=d.requirements.first(), name="결재", **kw)
            self.assertIsNone(store.parse_document(d, force=True), kw)
            self.assertEqual(Tag.objects.count(), 1, kw)

    def test_reparse_without_edits_still_replaces(self):
        from . import store
        d = self.rfp()
        before = set(d.requirements.values_list("pk", flat=True))
        Tag.objects.create(requirement=d.requirements.first(), name="자동 태그")   # 검수 안 한 규칙 태그는 보호하지 않음
        self.assertEqual(store.parse_document(d, force=True), 2)
        self.assertFalse(before & set(d.requirements.values_list("pk", flat=True)))

    def test_original_reappearing_keeps_edited_text_only_document(self):
        """텍스트만으로 등록한 문서의 요구사항을 고친 뒤 원본이 다시 생겨도 지우지 않는다"""
        import tempfile
        from pathlib import Path
        from . import store
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "원본").mkdir()
            (folder / "텍스트").mkdir()
            (folder / "텍스트" / "01_제안요청서.txt").write_text(self.layout, encoding="utf-8")
            for d in store.register_documents(self.n, folder):
                d.kind = Document.Kind.RFP
                d.save()
                store.parse_document(d)
            Requirement.objects.filter(req_id="SFR-001").update(name="고친 명칭", edited=True)
            (folder / "원본" / "01_제안요청서.hwp").write_bytes(b"dummy")
            docs = store.register_documents(self.n, folder)
            for d in docs:
                store.parse_document(d)
        self.assertEqual(Document.objects.count(), 1)
        self.assertEqual(len(docs), 1)
        self.assertEqual(Requirement.objects.count(), 2)
        self.assertTrue(Requirement.objects.filter(name="고친 명칭").exists())


class SearchExportPrivacyTests(TestCase):
    """g2b_search 결과 파일(JSON·CSV)에 담당자 개인정보를 남기지 않는다"""

    def test_search_files_drop_personal_fields(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest import mock
        from django.core.management import call_command
        from django.test import override_settings
        from .sources import g2b
        bid = {"bidNtceNo": "R26BK00000001", "bidNtceOrd": "000", "bidNtceNm": "ERP 구축", "bidNtceDt": "2026-11-01",
               "ntceInsttOfclNm": "홍길동", "ntceInsttOfclTelNo": "02-000-0000", "ntceInsttOfclEmailAdrs": "a@b.kr",
               "exctvNm": "김집행"}
        pre = {"bfSpecRgstNo": "R26BD00000001", "prdctClsfcNoNm": "ERP 구축", "rcptDt": "2026-11-01",
               "ofclNm": "홍길동", "ofclTelNo": "02-000-0000"}
        personal = ("홍길동", "02-000-0000", "a@b.kr", "김집행")
        with tempfile.TemporaryDirectory() as tmp, override_settings(RAW_DIR=Path(tmp)), \
                mock.patch.object(g2b, "search_bids", return_value=[bid]), \
                mock.patch.object(g2b, "search_prespecs", return_value=[pre]):
            call_command("g2b_search", "--name", "ERP", "--tag", "t", stdout=io.StringIO())
            files = sorted((Path(tmp) / "search").iterdir())
            self.assertEqual(len(files), 4)
            for f in files:
                text = f.read_text(encoding="utf-8-sig")
                for v in personal:
                    self.assertNotIn(v, text, f.name)
            saved = json.loads(next(Path(tmp, "search").glob("*_bid.json")).read_text(encoding="utf-8"))
            self.assertEqual(saved[0]["bidNtceNm"], "ERP 구축")   # 업무 정보는 그대로
