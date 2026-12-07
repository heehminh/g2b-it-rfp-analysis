"""분류 규칙 시험 — DB 없이 순수 함수만"""
from django.test import SimpleTestCase

from .classify import RULE_VERSION, classify, classify_biz_type, classify_fields, classify_org_type


class FieldTests(SimpleTestCase):
    def test_multi_field(self):
        f = classify_fields("차세대 ERP 및 업무포털 구축")
        self.assertIn("ERP", f)
        self.assertIn("업무포털", f)

    def test_primary_is_highest(self):
        self.assertEqual(classify_fields("전사적 자원관리(ERP) 시스템 구축")[0], "ERP")

    def test_group_portal(self):
        for t in ["그룹포털 구축", "그룹 포털 시스템 고도화", "통합포털 재구축", "임직원 포털 개편"]:
            self.assertIn("업무포털", classify_fields(t), t)

    def test_homepage_is_not_portal(self):
        self.assertNotIn("업무포털", classify_fields("대민 포털 홈페이지 구축"))

    def test_other_when_no_match(self):
        self.assertEqual(classify_fields("홈페이지 개편"), ["기타"])

    def test_maintenance_not_build(self):
        self.assertNotIn("정보시스템 구축·컨설팅", classify_fields("정보시스템 유지보수 용역"))

    def test_geo_excluded(self):
        self.assertNotIn("정보시스템 구축·컨설팅", classify_fields("버스정보시스템 구축"))


class BizTypeTests(SimpleTestCase):
    def test_types(self):
        for title, want in [("ERP 구축 감리", "감리"), ("정보화전략계획(ISP) 수립", "ISP·컨설팅"),
                            ("그룹웨어 유지보수", "유지보수·운영"), ("업무시스템 고도화", "고도화"),
                            ("포털 구축", "신규 구축"), ("청소 용역", "기타")]:
            self.assertEqual(classify_biz_type(title), want, title)


class OrgTypeTests(SimpleTestCase):
    def test_types(self):
        for org, want in [("서울특별시", "지자체"), ("경기도교육청", "교육기관"), ("한국철도공사", "공공기관"),
                          ("한국지능정보사회진흥원", "공공기관"), ("행정안전부", "중앙부처"), ("무슨회사", "기타")]:
            self.assertEqual(classify_org_type(org), want, org)


class ClassifyTests(SimpleTestCase):
    def test_result_shape(self):
        r = classify("ERP 구축", "서울특별시")
        self.assertEqual(r["primary_field"], r["fields"][0])
        self.assertEqual(r["rule_version"], RULE_VERSION)
