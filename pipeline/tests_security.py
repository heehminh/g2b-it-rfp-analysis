from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse


class LoginSecurityTests(TestCase):
    def setUp(self):
        cache.clear()
        User.objects.create_user("123456", password="Rfp-test-2026!x")

    def bad(self, name="123456"):
        return self.client.post("/accounts/login/", {"username": name, "password": "wrong"})

    def test_lockout_after_repeated_failures(self):
        for _ in range(settings.LOGIN_MAX_FAILS):
            self.assertEqual(self.bad().status_code, 200)
        self.assertEqual(self.bad().status_code, 429)
        # 잠긴 동안은 맞는 비밀번호도 거절
        r = self.client.post("/accounts/login/", {"username": "123456", "password": "Rfp-test-2026!x"})
        self.assertEqual(r.status_code, 429)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_lock_is_per_username(self):
        for _ in range(settings.LOGIN_MAX_FAILS):
            self.bad()
        self.assertEqual(self.bad("other").status_code, 200)

    def test_success_resets_counter(self):
        for _ in range(settings.LOGIN_MAX_FAILS - 1):
            self.bad()
        r = self.client.post("/accounts/login/", {"username": "123456", "password": "Rfp-test-2026!x"})
        self.assertEqual(r.status_code, 302)
        self.client.logout()
        self.assertEqual(self.bad().status_code, 200)

    def test_session_key_rotates_on_login(self):
        self.client.get("/accounts/login/")
        self.client.session.save()
        before = self.client.session.session_key
        self.client.post("/accounts/login/", {"username": "123456", "password": "Rfp-test-2026!x"})
        self.assertNotEqual(before, self.client.session.session_key)

    def test_logout_requires_post_and_ends_session(self):
        self.client.login(username="123456", password="Rfp-test-2026!x")
        self.assertEqual(self.client.get("/accounts/logout/").status_code, 405)
        self.client.post("/accounts/logout/")
        self.assertEqual(self.client.get(reverse("pipeline:home")).status_code, 302)

    def test_open_redirect_blocked(self):
        r = self.client.post("/accounts/login/?next=https://evil.example/",
                             {"username": "123456", "password": "Rfp-test-2026!x"})
        self.assertEqual(r.status_code, 302)
        self.assertNotIn("evil.example", r["Location"])


class CookieAndHeaderTests(TestCase):
    def test_cookie_flags(self):
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, "Lax")
        self.assertTrue(settings.CSRF_COOKIE_HTTPONLY)
        self.assertLessEqual(settings.SESSION_COOKIE_AGE, 12 * 3600)

    def test_headers(self):
        r = self.client.get("/accounts/login/")
        self.assertEqual(r["X-Frame-Options"], "DENY")
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        self.assertEqual(r["Referrer-Policy"], "same-origin")

    def test_no_wildcard_hosts(self):
        self.assertNotIn("*", settings.ALLOWED_HOSTS)

    @override_settings(DEBUG=False)
    def test_data_pages_need_login(self):
        for url in ("/", "/search/", "/projects/", "/trends/", "/drafts/", "/report/", "/upload/", "/me/"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn("/accounts/login/", r["Location"], url)

    def test_staff_pages_forbidden_for_members(self):
        u = User.objects.create_user("m1", password="Rfp-test-2026!x")
        self.client.force_login(u)
        for url in ("/members/", "/members/approvals/", "/manage/tags/", "/manage/hot-terms/", "/manage/runs/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)
