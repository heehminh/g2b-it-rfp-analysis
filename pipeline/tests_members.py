"""회원 관리(관리자 전용): 가입 승인·반려, 회원 조회"""
from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from .models import Draft, DraftMember


class MemberBase(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin1", password="pw-test-only", is_staff=True, first_name="관리팀 김관리")
        self.admin.last_login = timezone.now()
        self.admin.save()
        self.ac = Client()
        self.ac.force_login(self.admin)
        self.worker = User.objects.create_user("worker1", password="pw-test-only", first_name="경영지원팀 이일반",
                                               last_login=timezone.now())
        self.wc = Client()
        self.wc.force_login(self.worker)
        # 가입 신청 2건 (승인 전: 비활성 + 로그인한 적 없음), 정지 1건 (로그인한 적 있음)
        self.p1 = User.objects.create_user("newbie1", password="pw-test-only", first_name="총무팀 박신입", is_active=False)
        self.p2 = User.objects.create_user("newbie2", password="pw-test-only", first_name="재무팀 최신입", is_active=False)
        self.susp = User.objects.create_user("gone1", password="pw-test-only", first_name="퇴사자", is_active=False,
                                             last_login=timezone.now())

    def approve(self, user, action="approve", client=None):
        return (client or self.ac).post("/members/approvals/", {"user": user.pk, "action": action}, follow=True)


class AccessTests(MemberBase):
    def test_anonymous_goes_to_login(self):
        for url in ("/members/", "/members/approvals/"):
            r = Client().get(url)
            self.assertEqual(r.status_code, 302)
            self.assertIn("/accounts/login/", r["Location"])

    def test_normal_user_forbidden(self):
        for url in ("/members/", "/members/approvals/"):
            self.assertEqual(self.wc.get(url).status_code, 403, url)
        self.assertEqual(self.approve(self.p1, client=self.wc).status_code, 403)
        self.p1.refresh_from_db()
        self.assertFalse(self.p1.is_active)

    def test_nav_only_for_staff(self):
        self.assertIn('href="/members/"', self.ac.get("/").content.decode())
        self.assertNotIn('href="/members/"', self.wc.get("/").content.decode())

    def test_nav_and_home_show_pending_count(self):
        h = self.ac.get("/").content.decode()
        self.assertIn('aria-label="승인 대기 2건"', h)
        self.assertIn('href="/members/approvals/"', h)  # 홈의 안내 링크는 새 화면으로
        self.assertNotIn("/admin/", h)


class ApprovalTests(MemberBase):
    def test_lists_only_pending(self):
        h = self.ac.get("/members/approvals/").content.decode()
        self.assertIn("newbie1", h)
        self.assertIn("총무팀 박신입", h)
        self.assertIn("newbie2", h)
        self.assertNotIn("gone1", h)    # 정지 계정은 승인 대상이 아님
        self.assertNotIn("worker1", h)

    def test_approve_lets_user_log_in(self):
        self.assertFalse(Client().login(username="newbie1", password="pw-test-only"))
        r = self.approve(self.p1)
        self.assertContains(r, "newbie1님의 가입을 승인했습니다")
        self.p1.refresh_from_db()
        self.assertTrue(self.p1.is_active)
        self.assertTrue(Client().login(username="newbie1", password="pw-test-only"))
        self.assertNotContains(r, "총무팀 박신입")  # 대기 목록에서 사라짐

    def test_reject_deletes_pending_user(self):
        r = self.approve(self.p2, "reject")
        self.assertContains(r, "newbie2님의 가입 신청을 반려하고 삭제했습니다")
        self.assertFalse(User.objects.filter(username="newbie2").exists())
        User.objects.create_user("newbie2", password="x", is_active=False)  # 같은 사번으로 다시 신청 가능

    def test_cannot_touch_non_pending_accounts(self):
        for target in (self.susp, self.worker, self.admin):
            r = self.approve(target, "reject")
            self.assertContains(r, "승인 대기 중인 신청을 찾지 못했습니다")
            self.assertTrue(User.objects.filter(pk=target.pk).exists())
        r = self.approve(self.susp, "approve")
        self.susp.refresh_from_db()
        self.assertFalse(self.susp.is_active)  # 정지 해제는 관리자 화면에서
        self.assertContains(r, "찾지 못했습니다")

    def test_double_click_is_harmless(self):
        self.approve(self.p1)
        r = self.approve(self.p1)  # 이미 처리됨
        self.assertContains(r, "이미 처리되었을 수 있습니다")
        self.assertTrue(User.objects.get(pk=self.p1.pk).is_active)

    def test_empty_state(self):
        User.objects.filter(is_active=False, last_login__isnull=True).delete()
        self.assertContains(self.ac.get("/members/approvals/"), "승인을 기다리는 신청이 없습니다")


class MemberListTests(MemberBase):
    def test_lists_everyone_with_status_and_kind(self):
        h = self.ac.get("/members/").content.decode()
        for name in ("admin1", "worker1", "newbie1", "newbie2", "gone1"):
            self.assertIn(name, h)
        self.assertIn("사용 중", h)
        self.assertIn("승인 대기", h)
        self.assertIn("정지", h)
        self.assertIn("관리자", h)
        self.assertIn("일반 사용자", h)
        self.assertIn(f'href="/members/{self.worker.pk}/"', h)  # 사번을 누르면 회원 상세

    def test_search_and_status_filter(self):
        h = self.ac.get("/members/?q=총무").content.decode()
        self.assertIn("newbie1", h)
        self.assertNotIn("newbie2", h)
        h = self.ac.get("/members/?status=pending").content.decode()
        self.assertIn("newbie1", h)
        self.assertNotIn("worker1", h)
        self.assertNotIn("gone1", h)
        h = self.ac.get("/members/?status=suspended").content.decode()
        self.assertIn("gone1", h)
        self.assertNotIn("newbie1", h)
        h = self.ac.get("/members/?status=active").content.decode()
        self.assertIn("worker1", h)
        self.assertNotIn("newbie1", h)
        self.assertNotIn("gone1", h)

    def test_unknown_status_is_ignored(self):
        self.assertIn("newbie1", self.ac.get("/members/?status=<script>").content.decode())

    def test_draft_counts(self):
        mine = Draft.objects.create(owner=self.worker, title="내 초안")
        Draft.objects.create(owner=self.worker, title="내 초안2")
        DraftMember.objects.create(draft=Draft.objects.create(owner=self.admin, title="남의"), user=self.worker, role="viewer")
        h = self.ac.get("/members/?q=worker1").content.decode()
        self.assertIn('title="내가 쓴 초안 / 공유받은 초안">2 / 1<', h)
        self.assertEqual(mine.owner, self.worker)

    def test_no_passwords_shown(self):
        h = self.ac.get("/members/").content.decode()
        for u in User.objects.all():   # 저장된 해시(알고리즘과 관계없이)가 화면에 없어야 함
            self.assertNotIn(u.password.split("$")[-1], h)
            self.assertNotIn(u.password.split("$")[0] + "$", h)


class EmployeeNumberTests(MemberBase):
    """로그인·가입은 아이디 대신 사번"""
    def test_login_and_signup_ask_for_employee_number(self):
        for url in ("/accounts/login/", "/accounts/signup/"):
            h = Client().get(url).content.decode()
            self.assertIn("사번", h, url)
            self.assertNotIn("아이디", h, url)
        self.assertIn("사번 또는 비밀번호", Client().post("/accounts/login/", {"username": "x", "password": "y"}).content.decode())

    def test_signup_with_employee_number_waits_for_approval(self):
        c = Client()
        r = c.post("/accounts/signup/", {"username": "231234", "first_name": "기획팀 정사번",
                                         "password1": "복잡한-비밀번호-71828", "password2": "복잡한-비밀번호-71828"})
        self.assertEqual(r.status_code, 200)
        u = User.objects.get(username="231234")
        self.assertFalse(u.is_active)
        self.assertIn("231234", self.ac.get("/members/approvals/").content.decode())

    def test_people_are_shown_with_name_and_number(self):
        from . import collab
        self.assertEqual(collab.label(self.worker), "경영지원팀 이일반(worker1)")
        self.assertEqual(collab.label(User(username="231234")), "231234")
        d = Draft.objects.create(owner=self.worker, title="초안")
        self.assertIn("경영지원팀 이일반(worker1)", self.wc.get("/drafts/").content.decode())
        self.assertIn("경영지원팀 이일반(worker1)", self.wc.get(f"/drafts/{d.pk}/").content.decode())


class DepartmentTests(MemberBase):
    """이름과 부서를 따로 받는다 (부서는 선택)"""
    PW = "복잡한-비밀번호-71828"

    def signup(self, username, **extra):
        return Client().post("/accounts/signup/", {"username": username, "first_name": "홍길동", "password1": self.PW,
                                                   "password2": self.PW, **extra})

    def test_signup_form_has_separate_fields(self):
        h = Client().get("/accounts/signup/").content.decode()
        self.assertIn('name="first_name"', h)
        self.assertIn('name="department"', h)
        self.assertIn(">이름</label>", h)
        self.assertIn(">부서</label>", h)
        self.assertNotIn("이름·부서", h)
        self.assertLess(h.index('name="first_name"'), h.index('name="department"'))
        self.assertLess(h.index('name="department"'), h.index('name="password1"'))

    def test_department_is_optional(self):
        self.assertEqual(self.signup("240001").status_code, 200)
        u = User.objects.get(username="240001")
        self.assertEqual((u.first_name, u.is_active), ("홍길동", False))
        self.assertEqual(u.profile.department, "")
        self.assertEqual(self.signup("240002", department="  재무팀 ").status_code, 200)
        self.assertEqual(User.objects.get(username="240002").profile.department, "재무팀")

    def test_name_is_still_required(self):
        r = Client().post("/accounts/signup/", {"username": "240003", "first_name": "", "department": "재무팀",
                                                "password1": self.PW, "password2": self.PW})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(username="240003").exists())

    def test_approval_page_shows_name_and_department_columns(self):
        self.signup("240004", department="총무팀")
        h = self.ac.get("/members/approvals/").content.decode()
        self.assertIn("<th>이름</th><th>부서</th>", h)
        self.assertIn("총무팀", h)

    def test_member_list_search_by_department(self):
        self.signup("240005", department="전략기획실")
        h = self.ac.get("/members/?q=전략기획").content.decode()
        self.assertIn("240005", h)
        self.assertNotIn("worker1", h)
        self.assertIn("<th>이름</th><th>부서</th>", h)

    def test_mypage_edit_department(self):
        self.wc.post("/me/", {"first_name": "이일반", "department": "경영지원팀", "email": ""})
        self.worker.refresh_from_db()
        self.assertEqual((self.worker.first_name, self.worker.profile.department), ("이일반", "경영지원팀"))
        h = self.wc.get("/me/").content.decode()
        self.assertIn('value="경영지원팀"', h)
        self.wc.post("/me/", {"first_name": "이일반", "department": "", "email": ""})  # 비워서 지우기
        self.worker.refresh_from_db()
        self.assertEqual(self.worker.profile.department, "")

    def test_admin_edits_department(self):
        r = self.ac.post(f"/members/{self.worker.pk}/", {"action": "info", "username": "worker1", "first_name": "이일반",
                                                           "department": "인사팀", "email": ""}, follow=True)
        self.assertContains(r, "회원 정보를 저장했습니다")
        self.worker.refresh_from_db()
        self.assertEqual(self.worker.profile.department, "인사팀")
        self.assertIn("인사팀", self.ac.get(f"/members/{self.worker.pk}/").content.decode())

    def test_label_puts_department_first_and_skips_empty_parts(self):
        from . import collab
        from .models import Profile
        u = User(username="240009", first_name="박기획")
        self.assertEqual(collab.label(u), "박기획(240009)")
        self.worker.first_name = "이일반"
        self.worker.save()
        Profile.objects.create(user=self.worker, department="경영지원팀")
        w = User.objects.select_related("profile").get(pk=self.worker.pk)
        self.assertEqual(collab.label(w), "경영지원팀 이일반(worker1)")
        self.assertEqual(collab.label(User(username="240010")), "240010")


class SixDigitEmployeeNumberTests(TestCase):
    def post(self, username):
        return self.client.post("/accounts/signup/", {"username": username, "first_name": "홍길동",
                                "password1": "Rfp-test-2026!x", "password2": "Rfp-test-2026!x"})

    def test_only_six_digits_accepted(self):
        from django.contrib.auth.models import User
        for bad in ("12345", "1234567", "12345a", "abcdef", "１２３４５６"):
            self.assertEqual(self.post(bad).status_code, 200)
            self.assertFalse(User.objects.filter(username=bad).exists(), bad)
        self.assertEqual(self.post("654321").status_code, 200)
        self.assertTrue(User.objects.filter(username="654321").exists())

    def test_widget_hints(self):
        html = self.client.get("/accounts/signup/").content.decode()
        self.assertIn('maxlength="6"', html)
        self.assertIn('inputmode="numeric"', html)

    def test_password_toggle_script_loaded(self):
        html = self.client.get("/accounts/signup/").content.decode()
        self.assertIn("password-toggle.js", html)


class CounterTests(TestCase):
    def test_signup_employee_field_has_counter(self):
        h = self.client.get("/accounts/signup/").content.decode()
        self.assertIn("data-counter", h)
        self.assertIn("char-counter.js", h)
