"""접근성 보강(제목·레이블·랜드마크·폼 연결·표 구조)이 화면에 실제로 나가는지 확인"""
from django.contrib.auth.models import User
from django.test import TestCase

from .models import Draft, DraftItem
from .tests import StaffMixin


class LayoutTests(StaffMixin, TestCase):
    def test_landmarks_and_h1(self):
        h = self.client.get("/search/").content.decode()
        self.assertIn('class="skip" href="#main"', h)
        self.assertIn('<main id="main"', h)
        self.assertIn('<nav aria-label="주 메뉴">', h)
        self.assertIn('class="active" aria-current="page">검색<', h)
        self.assertEqual(h.count("<h1"), 1)  # 본문 h1 은 스크린리더용으로 남아 있다

    def test_search_controls_have_names(self):
        for url in ("/", "/search/", "/projects/"):
            h = self.client.get(url).content.decode()
            self.assertIn('type="search"', h)
            self.assertRegex(h, r'<input type="search"[^>]*aria-label="')
        h = self.client.get("/search/").content.decode()
        self.assertIn('<select name="mode" aria-label="검색 대상">', h)
        self.assertIn('<select name="category" aria-label="분류">', h)

    def test_wide_tables_are_scrollable_regions(self):
        h = self.client.get("/projects/").content.decode()
        self.assertIn('class="table-scroll" tabindex="0" role="region"', h)

    def test_messages_are_announced(self):
        r = self.client.post("/upload/", {}, follow=True)  # 오류 메시지 대신 폼 오류 연결을 본다
        h = r.content.decode()
        self.assertIn("aria-invalid", h)
        self.assertIn("aria-describedby", h)


class AuthFormTests(TestCase):
    def test_login_error_is_linked_to_inputs(self):
        h = self.client.post("/accounts/login/", {"username": "x", "password": "y"}).content.decode()
        self.assertIn('id="login-error" role="alert"', h)
        self.assertIn('aria-describedby="login-error"', h)
        self.assertIn('aria-invalid="true"', h)

    def test_signup_help_linked(self):
        h = self.client.get("/accounts/signup/").content.decode()
        self.assertRegex(h, r'aria-describedby="[^"]*_help"')


class DraftTableTests(StaffMixin, TestCase):
    def test_row_headers_are_th(self):
        d = Draft.objects.create(owner=self.user, title="초안", system="시스템")
        DraftItem.objects.create(draft=d, seq=0, category="SFR", name="결재선", definition="정의", detail="세부")
        h = self.client.get(f"/drafts/{d.pk}/").content.decode()
        self.assertEqual(h.count('<th scope="row" class="label"'), 7)
        self.assertNotIn('<td class="label">', h)
        self.assertIn('id="copied" class="muted" role="status"', h)
        # 한글(HWP) 붙여넣기 스크립트가 머리글 칸도 꾸민다
        self.assertIn('querySelectorAll("td, th")', h)
