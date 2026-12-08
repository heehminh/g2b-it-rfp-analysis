from django.test import TestCase


class TourTests(TestCase):
    def test_public_without_login(self):
        r = self.client.get("/tour/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "가상의 예시")
        self.assertContains(r, "공동 작성")

    def test_linked_from_login_and_topbar(self):
        self.assertContains(self.client.get("/accounts/login/"), "/tour/")
        self.assertContains(self.client.get("/tour/"), 'aria-current="page"')

    def test_no_real_data_leak(self):
        from .models import Project
        Project.objects.create(name="비밀사업XYZ")
        self.assertNotContains(self.client.get("/tour/"), "비밀사업XYZ")
