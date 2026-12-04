"""
python manage.py test pipeline

실제 제안요청서 없이 동작하는 최소 테스트 (요구사항 표 양식, 사업 묶기, 중복 없는 적재)
"""
from datetime import date

from django.test import TestCase

from . import store
from .docs import reqparse
from .models import Document, Notice, Project, Requirement, Source

LAYOUT_A = (
    "Ⅳ. 요구사항\n"
    "│ 요구사항 분류 │ 기능 요구사항 │ 요구사항 고유번호 │ SFR-001 │ 요구사항 명칭 │ 예산 편성 │ "
    "요구사항 상세설명 │ 정의 │ 예산 편성 기능 │ 세부 내용 │ ○ 예산 요구 등록 ○ 예산 조정 │ 산출정보 │ 설계서\n"
    "│ ① 요구사항 분류 │ 기능 요구사항 │ 요구사항 고유번호 │ SFR-002 │ 요구사항 명칭 │ 전자결재 │ "
    "정의 │ 결재 기능 │ 세부 내용 │ ◦ 결재선 지정 • 대결·전결\n"
)
LAYOUT_B = (
    "│ 고유번호 │ MAR-001 │ 요구사항 명 │ 유지관리 │ 정의 │ 시스템 유지관리 │ 세부내용 │ ❍ 장애 대응 ❍ 정기 점검\n"
)
LAYOUT_C = (
    "=== [p.1] ===\n"
    "요구사항 분류 기능 요구사항\n요구사항 고유번호 SFR-010\n요구사항 명 통합검색\n정의 문서 통합검색\n"
    "세부\n내용 ❍ 첨부파일 본문 검색 ❍ 권한별 검색\n산출정보 설계서\n"
)


class ReqParseTests(TestCase):
    def test_layout_a_with_circled_label(self):
        rows = reqparse.parse(LAYOUT_A)
        self.assertEqual([r["요구사항ID"] for r in rows], ["SFR-001", "SFR-002"])
        self.assertEqual(rows[0]["세부항목수"], 2)
        self.assertEqual(rows[0]["산출정보"], "설계서")
        self.assertEqual(rows[1]["세부항목수"], 2)

    def test_layout_b_uses_id_prefix_as_category(self):
        rows = reqparse.parse(LAYOUT_B)
        self.assertEqual(rows[0]["분류"], "MAR")
        self.assertEqual(rows[0]["세부항목수"], 2)

    def test_layout_c(self):
        rows = reqparse.parse(LAYOUT_C)
        self.assertEqual(rows[0]["요구사항ID"], "SFR-010")
        self.assertEqual(rows[0]["명칭"], "통합검색")
        self.assertEqual(rows[0]["세부항목수"], 2)


class GroupingTests(TestCase):
    def test_renotice_same_key(self):
        a = store.project_key("한국철도공사", "ERP 시스템 통합운영 컨설팅 용역(긴급)")
        b = store.project_key("한국철도공사", "(재공고)ERP 시스템 통합운영 컨설팅 용역(긴급)")
        self.assertEqual(a, b)
        c = store.project_key("코레일유통(주)", "2025년 정보시스템 운영 유지관리 용역(3차공고)")
        d = store.project_key("코레일유통", "2025년 정보시스템 운영 유지관리 용역")
        self.assertEqual(c, d)

    def test_prespec_and_bid_grouped_and_idempotent(self):
        pre = {"bfSpecRgstNo": "R26BD00000001", "prdctClsfcNoNm": "OO ERP 구축", "orderInsttNm": "조달청",
               "rlDminsttNm": "OO기관", "rcptDt": "2026-10-01 10:00:00", "asignBdgtAmt": "100000000"}
        bid = {"bidNtceNo": "R26BK00000002", "bidNtceOrd": "000", "bfSpecRgstNo": "R26BD00000001",
               "bidNtceNm": "OO 통합 ERP 구축 용역", "ntceInsttNm": "조달청", "dminsttNm": "OO기관",
               "bidNtceDt": "2026-11-01 09:00:00", "presmptPrce": "90909090"}
        for _ in range(2):  # 두 번 넣어도 같은 결과
            for src, it in ((Source.G2B_PRESPEC, pre), (Source.G2B_BID, bid)):
                n, _ = store.upsert_notice(src, store.g2b_fields(src, it), it)
                store.assign_project(n)
        self.assertEqual(Notice.objects.count(), 2)
        self.assertEqual(Project.objects.count(), 1)
        p = Project.objects.get()
        self.assertEqual(p.first_seen, date(2026, 10, 1))
        self.assertEqual(p.amount, 90909090)


    def test_yearly_renewal_is_separate_project(self):
        def bid(no, dt):
            return {"bidNtceNo": no, "bidNtceOrd": "000", "bidNtceNm": "정보시스템 통합유지관리 용역",
                    "ntceInsttNm": "OO기관", "dminsttNm": "OO기관", "bidNtceDt": dt}
        for it in (bid("R25BK00000001", "2025-03-05 10:00:00"), bid("R25BK00000002", "2025-03-20 10:00:00"),
                   bid("R26BK00000003", "2026-03-04 10:00:00")):
            n, _ = store.upsert_notice(Source.G2B_BID, store.g2b_fields(Source.G2B_BID, it), it)
            store.assign_project(n)
        self.assertEqual(Project.objects.count(), 2)  # 2025 재공고는 묶이고 2026 갱신은 따로
        self.assertEqual(sorted(p.first_seen.year for p in Project.objects.all()), [2025, 2026])


class DocumentRegisterTests(TestCase):
    def test_deleted_original_does_not_duplicate(self):
        import tempfile
        from pathlib import Path
        it = {"bidNtceNo": "R26BK00000009", "bidNtceOrd": "000", "bidNtceNm": "OO 그룹웨어 구축",
              "ntceInsttNm": "OO기관", "dminsttNm": "OO기관", "bidNtceDt": "2026-11-01 09:00:00"}
        n, _ = store.upsert_notice(Source.G2B_BID, store.g2b_fields(Source.G2B_BID, it), it)
        store.assign_project(n)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "원본").mkdir()
            (folder / "텍스트").mkdir()
            orig = folder / "원본" / "01_제안요청서.hwp"
            orig.write_bytes(b"dummy")
            (folder / "텍스트" / "01_제안요청서.txt").write_text(LAYOUT_A, encoding="utf-8")
            for d in store.register_documents(n, folder):
                store.parse_document(d)
            self.assertEqual(Requirement.objects.count(), 2)
            orig.unlink()  # 보안 프로그램이 원본을 지운 경우
            for d in store.register_documents(n, folder):
                store.parse_document(d)
            self.assertEqual(Document.objects.count(), 1)
            self.assertEqual(Requirement.objects.count(), 2)


class AdminPagesTests(TestCase):
    def test_changelists_open(self):
        from django.contrib.auth.models import User
        self.client.force_login(User.objects.create_superuser("t", "t@example.com", "pw"))
        for m in ("project", "notice", "document", "requirement", "tag", "run"):
            r = self.client.get(f"/admin/pipeline/{m}/")
            self.assertEqual(r.status_code, 200, m)
