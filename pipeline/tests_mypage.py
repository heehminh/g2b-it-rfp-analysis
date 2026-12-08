"""마이페이지와 말투 변환 화면 제거"""
from django.contrib.auth.models import User
from django.test import Client, TestCase

from .models import Draft, DraftMember
from .tests import StaffMixin


class MyPageTests(StaffMixin, TestCase):
    def test_requires_login(self):
        c = Client()
        for url in ("/me/", "/me/password/"):
            r = c.get(url)
            self.assertEqual(r.status_code, 302)
            self.assertIn("/accounts/login/", r["Location"])

    def test_shows_info_and_drafts(self):
        other = User.objects.create_user("boss", password="pw-test-only")
        Draft.objects.create(owner=self.user, title="내가 쓴 초안")
        shared = Draft.objects.create(owner=other, title="공유받은 초안")
        DraftMember.objects.create(draft=shared, user=self.user, role="viewer")
        Draft.objects.create(owner=other, title="남의 초안")
        h = self.client.get("/me/").content.decode()
        self.assertIn("staff1", h)
        self.assertIn("내가 쓴 초안", h)
        self.assertIn("공유받은 초안", h)
        self.assertIn("보기 전용", h)
        self.assertNotIn("남의 초안", h)
        self.assertIn('class="active"', self.client.get("/search/").content.decode())  # 메뉴는 그대로

    def test_nav_has_mypage_not_convert(self):
        h = self.client.get("/").content.decode()
        self.assertIn('href="/me/"', h)
        self.assertNotIn("말투 변환", h)
        self.assertNotIn("/convert/", h)
        self.assertEqual(self.client.get("/convert/").status_code, 404)
        self.assertIn('aria-current="page">마이페이지<', self.client.get("/me/").content.decode())

    def test_edit_profile(self):
        r = self.client.post("/me/", {"first_name": "경영지원팀 홍길동", "email": "hong@example.com"}, follow=True)
        self.assertContains(r, "내 정보를 저장했습니다")
        self.user.refresh_from_db()
        self.assertEqual((self.user.first_name, self.user.email), ("경영지원팀 홍길동", "hong@example.com"))

    def test_profile_requires_name_and_cannot_change_username_or_role(self):
        r = self.client.post("/me/", {"first_name": "", "email": ""})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "aria-invalid")
        self.client.post("/me/", {"first_name": "이름", "username": "hacker", "is_staff": "on", "is_superuser": "on"})
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "staff1")
        self.assertFalse(self.user.is_superuser)

    def test_change_password_keeps_login(self):
        r = self.client.post("/me/password/", {"old_password": "pw-test-only", "new_password1": "새-비밀번호-48271",
                                               "new_password2": "새-비밀번호-48271"}, follow=True)
        self.assertContains(r, "비밀번호를 변경했습니다")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("새-비밀번호-48271"))
        self.assertEqual(self.client.get("/me/").status_code, 200)  # 로그아웃되지 않음

    def test_change_password_rejects_wrong_old_password(self):
        r = self.client.post("/me/password/", {"old_password": "틀림", "new_password1": "새-비밀번호-48271",
                                               "new_password2": "새-비밀번호-48271"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "aria-invalid")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("pw-test-only"))
