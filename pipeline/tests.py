"""
python manage.py test pipeline

실제 제안요청서 없이 동작하는 최소 테스트 (요구사항 표 양식, 사업 묶기, 중복 없는 적재)
"""
from datetime import date
from pathlib import Path

from django.test import TestCase

from . import drafting, store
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

    def test_halfwidth_circle_bullet(self):
        text = ("│ 요구사항 분류 │ 기능 요구사항 │ 요구사항 고유번호 │ FUN-003 │ 요구사항 이름 │ 채용검증 │ "
                "요구사항 상세설명 │ 정의 │ 채용검증 개선 │ 세부내용 │ ￮ 기능개선 - 개선하여야 함 ￮ 신규 기능 개발 │ 산출정보 │ 설계서\n")
        rows = reqparse.parse(text)
        self.assertEqual(rows[0]["요구사항ID"], "FUN-003")
        self.assertEqual(rows[0]["세부항목수"], 2)
        self.assertEqual(rows[0]["명칭"], "채용검증")  # '요구사항 이름' 라벨

    def test_layout_c(self):
        rows = reqparse.parse(LAYOUT_C)
        self.assertEqual(rows[0]["요구사항ID"], "SFR-010")
        self.assertEqual(rows[0]["명칭"], "통합검색")
        self.assertEqual(rows[0]["세부항목수"], 2)


APPENDIX = (
    "│ Ⅲ. 정보보안 준수\n1. 공통사항\n가. 사업 수행 과정에서 취득한 자료는 외부에 유출해서는 안 됨\n"
    "│ 4 │ │ 제안서 작성요령\n가. 제안서의 효력\n○ 제안서 내용은 계약서와 같은 효력이 있음\n"
    "[별지 1] 보안서약서\n○ 본인은 보안 사항을 준수할 것을 서약함\n" * 20
)


class ReqParseLastRowTests(TestCase):
    """마지막 요구사항 행이 문서 끝(제안서 작성요령·별지 등)까지 빨아들이지 않는지"""

    ROWS = (
        "│ 요구사항 분류 │ 기능 요구사항 │ 요구사항 고유번호 │ SFR-001 │ 요구사항 명칭 │ 예산 편성 │ "
        "정의 │ 예산 편성 기능 │ 세부 내용 │ ○ 예산 요구 등록\n○ 예산 조정 │ 산출정보 │ 설계서\n"
        "나. 품질 요구사항\n"
    )

    def test_last_row_with_output_cell_stops_at_its_line(self):
        last = ("│ 요구사항 분류 │ 기능 요구사항 │ 요구사항 고유번호 │ SFR-002 │ 요구사항 명칭 │ 전자결재 │ "
                "정의 │ 결재 기능 │ 세부 내용 │ ○ 결재선 지정\n○ 대결·전결 │ 산출정보 │ 화면설계서\n")
        rows = reqparse.parse(self.ROWS + last + APPENDIX)
        self.assertEqual([r["요구사항ID"] for r in rows], ["SFR-001", "SFR-002"])
        self.assertEqual(rows[1]["세부항목수"], 2)          # 줄을 넘어간 세부내용은 그대로
        self.assertEqual(rows[1]["산출정보"], "화면설계서")
        self.assertNotIn("서약", rows[1]["세부내용"] + rows[1]["산출정보"])

    def test_last_row_without_output_cell_keeps_as_many_lines_as_other_rows(self):
        last = ("│ 요구사항 분류 │ 기능 요구사항 │ 요구사항 고유번호 │ SFR-002 │ 요구사항 명칭 │ 전자결재 │ "
                "정의 │ 결재 기능 │ 세부 내용 │ ○ 결재선 지정\n○ 대결·전결\n")
        rows = reqparse.parse(self.ROWS + last + APPENDIX)
        self.assertEqual(rows[1]["세부항목수"], 2)
        self.assertNotIn("정보보안", rows[1]["세부내용"])
        self.assertNotIn("서약", rows[1]["세부내용"])

    def test_heading_box_after_last_row_is_cut(self):
        last = ("│ 요구사항 분류 │ 기능 요구사항 │ 요구사항 고유번호 │ SFR-002 │ 요구사항 명칭 │ 전자결재 │ "
                "정의 │ 결재 기능 │ 세부 내용 │ ○ 결재선 지정 ○ 대결·전결\n")
        rows = reqparse.parse(self.ROWS + "가\n나\n다\n" + last + APPENDIX)   # 다른 행이 여러 줄이어도 대제목에서 끊김
        self.assertEqual(rows[-1]["세부항목수"], 2)
        self.assertNotIn("제안서", rows[-1]["세부내용"])

    def test_middle_rows_unchanged(self):
        last = ("│ 요구사항 분류 │ 기능 요구사항 │ 요구사항 고유번호 │ SFR-002 │ 요구사항 명칭 │ 전자결재 │ "
                "정의 │ 결재 기능 │ 세부 내용 │ ○ 결재선 지정\n")
        with_tail, without = reqparse.parse(self.ROWS + last + APPENDIX), reqparse.parse(self.ROWS + last)
        self.assertEqual(with_tail[0], without[0])
        self.assertEqual(with_tail, without)

    def test_layout_c_last_body_stops_at_appendix(self):
        one = ("요구사항 분류 기능 요구사항\n요구사항 고유번호 SFR-0{n}\n요구사항 명 기능{n}\n정의 기능{n} 정의\n"
               "세부\n내용 ❍ 첫째 항목 ❍ 둘째 항목\n산출정보 설계서\n")
        text = "".join(one.format(n=n) for n in range(10, 13)) + "[붙임 1] 보안서약서\n❍ 서약함\n" * 50
        rows = reqparse.parse(text)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[-1]["세부항목수"], 2)
        self.assertEqual(rows[-1]["산출정보"], "설계서")

    def test_layout_c_last_body_limited_by_other_bodies(self):
        one = ("요구사항 분류 기능 요구사항\n요구사항 고유번호 SFR-0{n}\n요구사항 명 기능{n}\n정의 기능{n} 정의\n"
               "세부\n내용 ❍ 첫째 항목 ❍ 둘째 항목\n")
        text = "".join(one.format(n=n) for n in range(10, 13)) + "제안서 작성 안내 ❍ 아무 내용\n" * 200
        rows = reqparse.parse(text)
        self.assertLess(len(rows[-1]["세부내용"]), 300)
        self.assertGreaterEqual(rows[-1]["세부항목수"], 2)


class ReqParseLayoutDTests(TestCase):
    """붙여 쓴 라벨(요구사항고유번호·요구사항명)과 중간 코드가 있는 번호 (SFR-MIS-001, SFR-기술서비스-001)"""
    TEXT = chr(10).join([
        "❍ 시스템 장비구성 요구사항(ECR)",
        "│ 요구사항고유번호 │ ECR-001 │ 요구사항명 │ 인프라 구성 │ 분류 │ 시스템 장비구성 요구사항 요구사항 │ 응락수준 │ 필수 │ "
        "요구사항 상세설명 │ 정의 │ 환경 구성 │ 세부내용 │ ◦ 운영 서버 이관 - 기관과 협의",
        "❍ 기능 요구사항(SFR)",
        "│ 요구사항고유번호 │ SFR-MIS-001 │ 요구사항명 │ 급여관리 │ 분류 │ 기능 요구사항 │ 응락수준 │ 필수 │ "
        "요구사항 상세설명 │ 정의 │ 급여일할계산 │ 세부내용 │ ◦ 일할 계산 - 중도 퇴사자 ◦ 통계 화면 - 월별",
        "│ 요구사항고유번호 │ SFR-기술서비스-012 │ 요구사항명 │ 인력 지원 │ 분류 │ 기능 요구사항 │ 정의 │ 상주 인력 │ 세부내용 │ ◦ 상주",
    ]) + chr(10)

    def test_layout_d_rows_ids_and_category(self):
        rows = reqparse.parse(self.TEXT)
        self.assertEqual([r["요구사항ID"] for r in rows], ["ECR-001", "SFR-MIS-001", "SFR-기술서비스-012"])
        self.assertEqual(rows[1]["명칭"], "급여관리")
        self.assertEqual(rows[1]["분류"], "기능 요구사항")
        self.assertEqual(rows[1]["정의"], "급여일할계산")
        self.assertEqual(rows[1]["세부항목수"], 2)

    def test_older_layouts_unchanged_by_new_id_rule(self):
        self.assertEqual([r["요구사항ID"] for r in reqparse.parse(LAYOUT_A)], ["SFR-001", "SFR-002"])
        self.assertEqual(reqparse.parse(LAYOUT_B)[0]["요구사항ID"], "MAR-001")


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


class NoDjangoAdminTests(TestCase):
    """Django 관리자 화면은 쓰지 않는다 (직접 만든 관리 화면으로 대체)"""
    def test_admin_is_gone(self):
        from django.contrib.auth.models import User
        self.client.force_login(User.objects.create_superuser("t", "t@example.com", "pw"))
        for url in ("/admin/", "/admin/login/", "/admin/pipeline/project/", "/accounts/password_reset/",
                    "/accounts/password_change/"):
            self.assertEqual(self.client.get(url).status_code, 404, url)

    def test_login_and_logout_still_work(self):
        from django.contrib.auth.models import User
        User.objects.create_user("w1", password="pw-test-only")
        self.assertEqual(self.client.get("/accounts/login/").status_code, 200)
        self.assertTrue(self.client.login(username="w1", password="pw-test-only"))
        r = self.client.post("/accounts/logout/")
        self.assertEqual(r.status_code, 302)  # 관리자 앱의 '로그아웃됨' 화면 없이 로그인 화면으로
        self.assertIn("/accounts/login/", r["Location"])


# ---------------------------------------------------------------- 직원용 화면

def make_hwpx(rows: list[list[str]], heading: str = "Ⅳ. 요구사항") -> bytes:
    """테스트용 최소 HWPX: 제목 문단 + 행마다 표 하나"""
    import io
    import zipfile
    from xml.sax.saxutils import escape as x

    def cell(t):
        return f"<hp:tc><hp:p><hp:t>{x(t)}</hp:t></hp:p></hp:tc>"
    body = f"<hp:p><hp:t>{x(heading)}</hp:t></hp:p>" + "".join(
        "<hp:tbl>" + "".join(cell(c) for c in r) + "</hp:tbl>" for r in rows)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Contents/section0.xml", f'<?xml version="1.0" encoding="UTF-8"?><hs:sec>{body}</hs:sec>')
    return buf.getvalue()


HWPX_ROWS = [
    ["요구사항 분류", "기능 요구사항", "요구사항 고유번호", "SFR-001", "요구사항 명칭", "예산 편성",
     "요구사항 상세설명", "정의", "예산 편성 기능", "세부 내용", "○ 예산 요구 등록 ○ 예산 조정", "산출정보", "설계서"],
    ["요구사항 분류", "기능 요구사항", "요구사항 고유번호", "SFR-002", "요구사항 명칭", "전자결재",
     "정의", "결재 기능", "세부 내용", "○ 결재선 지정 ○ 대결·전결"],
]


class StaffMixin:
    """로그인한 직원 + 임시 RFP 폴더"""
    def setUp(self):
        import tempfile
        from pathlib import Path

        from django.contrib.auth.models import User
        from django.test import override_settings
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        ov = override_settings(RFP_DIR=Path(self.tmp.name))
        ov.enable()
        self.addCleanup(ov.disable)
        self.user = User.objects.create_user("staff1", password="pw-test-only")
        self.client.force_login(self.user)

    def upload(self, name="OO_제안요청서.hwpx", data=None, **extra):
        from django.core.files.uploadedfile import SimpleUploadedFile
        post = {"title": "OO 경영지원시스템 구축", "org": "OO기관", "files": SimpleUploadedFile(name, data or make_hwpx(HWPX_ROWS))}
        post.update(extra)
        return self.client.post("/upload/", post)


class StaffViewTests(StaffMixin, TestCase):
    def test_anonymous_redirected_to_login(self):
        self.client.logout()
        for url in ("/", "/search/", "/projects/", "/upload/", "/drafts/", "/drafts/new/"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn("/accounts/login/", r["Location"], url)

    def test_upload_hwpx_parses_requirements(self):
        r = self.upload()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Document.objects.count(), 1)
        d = Document.objects.get()
        self.assertEqual(d.kind, Document.Kind.RFP)
        self.assertIn("SFR-001", d.text)
        self.assertEqual(Requirement.objects.count(), 2)
        self.assertEqual(Notice.objects.get().source, Source.MANUAL)

    def test_same_file_twice_is_one_document(self):
        self.upload()
        r = self.upload(title="다른 이름으로 다시 올림")
        self.assertContains(r, "이미 등록된 파일")
        self.assertEqual(Document.objects.count(), 1)
        self.assertEqual(Notice.objects.count(), 1)
        self.assertEqual(Requirement.objects.count(), 2)

    def test_upload_then_collect_same_notice(self):
        self.upload(notice_no="R26BK00000077")
        n = Notice.objects.get()
        self.assertEqual((n.source, n.notice_no, n.notice_ord), (Source.G2B_BID, "R26BK00000077", "000"))
        it = {"bidNtceNo": "R26BK00000077", "bidNtceOrd": "000", "bidNtceNm": "OO 경영지원시스템 구축",
              "ntceInsttNm": "OO기관", "dminsttNm": "OO기관", "bidNtceDt": "2026-11-01 09:00:00"}
        n2, _ = store.upsert_notice(Source.G2B_BID, store.g2b_fields(Source.G2B_BID, it), it)
        store.assign_project(n2)
        self.assertEqual(Notice.objects.count(), 1)
        self.assertEqual(Project.objects.count(), 1)

    def test_bad_extension_rejected(self):
        r = self.upload(name="목록.csv", data=b"a,b")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Document.objects.count(), 0)
        self.assertContains(r, "HWP·HWPX·PDF 파일만")

    def test_pages_open(self):
        self.upload()
        p, d = Project.objects.get(), Document.objects.get()
        for url in ("/", "/search/", "/search/?q=결재&mode=req", "/search/?q=예산&mode=text",
                    "/search/?category=SFR", "/projects/", f"/projects/{p.pk}/", f"/documents/{d.pk}/?q=예산",
                    "/upload/", "/drafts/", "/drafts/new/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertContains(self.client.get("/search/?q=결재선&mode=req"), "SFR-002")

    def test_search_suggest_names(self):
        self.upload()
        names = [i["name"] for i in self.client.get("/search/suggest/?q=결재").json()["items"]]
        self.assertIn("전자결재", names)
        self.assertEqual(self.client.get("/search/suggest/?q=").json(), {"items": []})
        self.assertEqual(self.client.get("/search/suggest/?q=없는말").json(), {"items": []})

    def test_draft_flow(self):
        from .models import Draft, DraftItem
        r = self.client.post("/drafts/new/", {"title": "테스트 초안", "system": "업무포털", "memo": ""})
        draft = Draft.objects.get()
        self.assertRedirects(r, f"/drafts/{draft.pk}/")
        self.client.post(f"/drafts/{draft.pk}/items/new/", {
            "category": "SFR", "name": "모바일 결재", "actions": "결재 요청 푸시 알림\n첨부파일 미리보기 가능 (20MB 이하)",
            "integrations": "SSO", "constraints": "", "definition": "", "problem": "", "users": "", "detail": "", "output": ""})
        it = DraftItem.objects.get()
        self.assertEqual(it.req_id, "SFR-001")
        self.assertIn("○ 첨부파일 미리보기(20MB 이하)가 가능하여야 함", it.detail)
        self.assertIn("○ SSO와 연계하여야 함", it.detail)
        r = self.client.get(f"/drafts/{draft.pk}/")
        self.assertContains(r, "SFR-001")
        r = self.client.get(f"/drafts/{draft.pk}/export.xlsx")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"PK"))
        # 사람이 고친 세부내용은 다시 저장해도 덮어쓰지 않음
        self.client.post(f"/drafts/{draft.pk}/items/{it.pk}/", {
            "category": "SFR", "name": "모바일 결재", "actions": "승인 처리", "integrations": "", "constraints": "",
            "definition": it.definition, "problem": "", "users": "", "detail": "직접 쓴 문장", "output": it.output})
        it.refresh_from_db()
        self.assertEqual(it.detail, "직접 쓴 문장")
        self.assertEqual(it.suggested_detail, "○ 승인을 처리하여야 함")

    def test_other_users_draft_hidden(self):
        from django.contrib.auth.models import User

        from .models import Draft
        other = User.objects.create_user("staff2", password="pw-test-only")
        d = Draft.objects.create(title="남의 초안", owner=other)
        for url in (f"/drafts/{d.pk}/", f"/drafts/{d.pk}/edit/", f"/drafts/{d.pk}/items/new/", f"/drafts/{d.pk}/export.xlsx"):
            self.assertEqual(self.client.get(url).status_code, 404, url)
        self.assertNotContains(self.client.get("/drafts/"), "남의 초안")


class DraftingRuleTests(TestCase):
    def test_batchim(self):
        from .drafting import has_batchim, josa
        self.assertTrue(has_batchim("결재선"))
        self.assertFalse(has_batchim("미리보기"))
        self.assertTrue(has_batchim("HTML"))      # 엘
        self.assertFalse(has_batchim("API"))      # 아이
        self.assertTrue(has_batchim("단계 3"))    # 삼
        self.assertEqual(josa("ERP", "을", "를"), "ERP를")

    def test_to_sentence(self):
        from .drafting import to_sentence
        cases = {
            "결재 요청 푸시 알림": "결재 요청 푸시 알림 기능을 제공하여야 함",
            "첨부파일 미리보기 가능 (20MB 이하)": "첨부파일 미리보기(20MB 이하)가 가능하여야 함",
            "OCR 지원": "OCR을 지원하여야 함",
            "SSO 연계": "SSO와 연계하여야 함",
            "그룹웨어 연동": "그룹웨어와 연동하여야 함",
            "통합검색 기능": "통합검색 기능을 제공하여야 함",
        }
        for phrase, want in cases.items():
            self.assertEqual(to_sentence(phrase), (want, True), phrase)
        # 이미 문장이거나 절이 섞인 구절은 그대로
        self.assertEqual(to_sentence("반려하면 기안자에게 알림"), ("반려하면 기안자에게 알림", False))
        self.assertEqual(to_sentence("로그를 보관하여야 함."), ("로그를 보관하여야 함", False))

    def test_lint(self):
        from types import SimpleNamespace

        from .drafting import lint
        it = SimpleNamespace(name="통합검색", definition="", detail="○ 신속한 검색을 제공하여야 함 (OO공사 방식)", suggested_detail="")
        w = lint(it, ["OO공사"])
        self.assertTrue(any("신속한" in x for x in w))
        self.assertTrue(any("OO공사" in x for x in w))

    def test_lint_org_citation_not_flagged(self):
        """기관 이름이 지침·가이드를 인용하는 자리면 다른 기관 흔적으로 보지 않음"""
        from types import SimpleNamespace

        from .drafting import lint
        orgs = ["행정안전부"]
        for ok in ("○ 행정안전부 「소프트웨어 개발보안 가이드」에 따라 개발하여야 함",
                   "○ 행정안전부에서 발간한 개발보안 가이드를 준용하여야 함",
                   "○ 행정안전부 고시 제2026-1호를 준수하여야 함",
                   "웹사이트 품질관리 지침 │ 행정안전부"):   # 준수 표준 표: 지침 이름 뒤에 기관
            it = SimpleNamespace(name="시큐어코딩", definition="", detail=ok, suggested_detail="")
            self.assertFalse([x for x in lint(it, orgs) if "다른 기관" in x], ok)
        it = SimpleNamespace(name="연계", definition="", detail="○ 행정안전부 업무포털 사용자 정보를 연계하여야 함",
                             suggested_detail="")
        self.assertTrue([x for x in lint(it, orgs) if "다른 기관" in x])
        # 앞 줄의 '지침'은 보지 않음 (줄마다 봄)
        it.detail = "○ 개발보안 지침을 준수하여야 함\n○ 행정안전부 업무포털 연계"
        self.assertTrue([x for x in lint(it, orgs) if "다른 기관" in x])
        # 한 곳은 인용이어도 다른 곳이 흔적이면 알림
        it.detail = "○ 행정안전부 「가이드」 준수\n○ 행정안전부 업무포털 연계"
        self.assertTrue([x for x in lint(it, orgs) if "다른 기관" in x])


class UploadNamingTests(StaffMixin, TestCase):
    def test_reupload_after_original_deleted(self):
        self.upload(name="제안요청서.hwpx", notice_no="R26BK00000055")
        d = Document.objects.get()
        orig = Path(d.path)
        (orig if orig.is_absolute() else store.settings.BASE_DIR / orig).unlink()  # 보안 프로그램이 지운 경우
        rows = [r[:] for r in HWPX_ROWS]
        rows[0][5] = "예산 편성(수정)"
        r = self.upload(name="제안요청서.hwpx", data=make_hwpx(rows), notice_no="R26BK00000055")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Document.objects.count(), 2)
        self.assertEqual(len(set(Document.objects.values_list("file_name", flat=True))), 2)

    def test_upload_to_collected_notice_with_same_name(self):
        import tempfile
        it = {"bidNtceNo": "R26BK00000088", "bidNtceOrd": "000", "bidNtceNm": "OO 업무포털 구축",
              "ntceInsttNm": "OO기관", "dminsttNm": "OO기관", "bidNtceDt": "2026-11-01 09:00:00"}
        n, _ = store.upsert_notice(Source.G2B_BID, store.g2b_fields(Source.G2B_BID, it), it)
        store.assign_project(n)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "원본").mkdir(); (folder / "텍스트").mkdir()
            (folder / "원본" / "01_제안요청서.hwpx").write_bytes(b"collected")
            (folder / "텍스트" / "01_제안요청서.txt").write_text(LAYOUT_A, encoding="utf-8")
            store.register_documents(n, folder)
        r = self.upload(name="제안요청서.hwpx", notice_no="R26BK00000088")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Notice.objects.count(), 1)
        self.assertEqual(Document.objects.count(), 2)


class SignupTests(TestCase):
    def test_signup_needs_approval(self):
        from django.contrib.auth.models import User
        self.assertEqual(self.client.get("/accounts/signup/").status_code, 200)
        r = self.client.post("/accounts/signup/", {"username": "123456", "first_name": "홍길동 정보화팀",
                                                   "password1": "Rfp-test-2026!x", "password2": "Rfp-test-2026!x"})
        self.assertEqual(r.status_code, 200)
        u = User.objects.get(username="123456")
        self.assertFalse(u.is_active)
        self.assertFalse(self.client.login(username="123456", password="Rfp-test-2026!x"))
        u.is_active = True
        u.save()
        self.assertTrue(self.client.login(username="123456", password="Rfp-test-2026!x"))


class MeetingMinutesConvertTests(TestCase):
    """'하고 싶은 것'에 화살표·오타·문장 중간 구어가 섞인 경우 (실제로 받은 입력)"""

    def test_arrow_typo_and_mid_sentence_verbs(self):
        text = ("회의록 문서작성 기능\n-> 메타데이터 만들고 표준 회의록 양식 줘서 초안 작성할 수 잇게 \n"
                "회의 일시나 참석자 정보 자동으로 저장해주고 회의록 완성되면 pdf로 내보내기 기능")
        rows = drafting.convert(text)
        self.assertTrue(all(r["ok"] for r in rows))
        self.assertEqual([r["sentence"] for r in rows], [
            "회의록 문서작성 기능을 제공하여야 함",
            "메타데이터를 생성하고 표준 회의록 양식을 제공하여 초안을 작성할 수 있어야 함",
            "회의 일시 및 참석자 정보를 자동으로 저장하여야 함",
            "회의록 완성 시 pdf로 내보내기 기능을 제공하여야 함",
        ])

    def test_structure_kept(self):
        # 첫 줄 = 항목, '- …' 줄 = 하위 항목 → 세부내용도 '￮ 항목 / - 하위' 구조로
        from types import SimpleNamespace
        text = ("회의록 문서작성 기능\n- 메타데이터 만들고 \n- 표준 회의록 양식 줘서 초안 작성할 수 잇게\n"
                "- 회의 일시나 참석자 정보 자동으로 저장해주고\n- 회의록 완성되면 pdf로 내보내기 기능")
        self.assertEqual([lv for _, lv in drafting.split_units_with_level(text)], [0, 1, 1, 1, 1])
        self.assertEqual([lv for _, lv in drafting.split_units_with_level("- 조회\n- 출력")], [0, 0])  # 위 항목이 없으면 모두 항목
        self.assertEqual([lv for _, lv in drafting.split_units_with_level("결재\n  알림 발송\nㄴ 엑셀 출력\n통계")], [0, 1, 1, 0])
        detail, _ = drafting.suggest_detail(SimpleNamespace(actions=text, constraints="- 개인정보 암호화", integrations=""))
        self.assertEqual(detail, "\n".join([
            "○ 회의록 문서작성 기능을 제공하여야 함",
            "  - 메타데이터를 생성하여야 함",
            "  - 표준 회의록 양식을 제공하여 초안을 작성할 수 있어야 함",
            "  - 회의 일시 및 참석자 정보를 자동으로 저장하여야 함",
            "  - 회의록 완성 시 pdf로 내보내기 기능을 제공하여야 함",
            "○ 개인정보를 암호화하여야 함",  # 제약 조건은 따로: 위 기능의 하위 항목이 되지 않음
        ]))

    def test_noun_style_endings_include_common_verbs(self):
        from . import style
        self.assertEqual(style.ending_of("회의 일시 및 참석자 정보를 자동으로 저장"), "명사형")
        self.assertEqual(style.ending_of("정보가 자동으로 저장되어야 함"), "하여야 함")

    def test_leftover_colloquial_is_not_marked_converted(self):
        row = drafting.convert("양식 쫙 줘서 알아서 해줘서 좋게")[0]
        self.assertFalse(row["ok"])
        self.assertIn("그러나 하나만", drafting.convert("그러나 하나만 선택")[0]["sentence"])  # 명사가 아닌 나는 그대로


class NaturalLanguageTests(TestCase):
    """평소 말투 → 제안요청서 문장 (기본 문체)"""
    CASES = [
        ("결재 올리면 폰으로 알림 가게 해줘", "결재 상신 시 모바일로 알림을 발송하여야 함"),
        ("첨부파일도 미리 볼 수 있었으면 좋겠어", "첨부파일 미리보기가 가능하여야 함"),
        ("조회 결과는 엑셀로 뽑을 수 있게 해주세요", "조회 결과는 엑셀로 출력할 수 있어야 함"),
        ("부서별로 통계 보여주는 화면 필요", "부서별로 통계를 표출하는 화면을 제공하여야 함"),
        ("반려하면 기안자에게 알림", "반려 시 기안자에게 알림을 발송하여야 함"),
        ("인사 데이터는 매일 밤에 ERP에서 가져와야 해", "인사 데이터는 매일 밤에 ERP에서 연계하여야 함"),
        ("보고서 출력", "보고서를 출력하여야 함"),
    ]

    def test_cases(self):
        from .drafting import convert
        for text, want in self.CASES:
            rows = convert(text)
            self.assertEqual(len(rows), 1, text)
            self.assertTrue(rows[0]["ok"], text)
            self.assertEqual(rows[0]["sentence"], want, text)

    def test_split_and_untouched(self):
        from .drafting import convert
        rows = convert("그룹웨어랑 연동돼야 하고 조회 결과는 엑셀로 뽑을 수 있게 해주세요\n퇴직자는 로그인 못 하게 막아줘")
        self.assertEqual([r["sentence"] for r in rows],
                         ["그룹웨어와 연동하여야 함", "조회 결과는 엑셀로 출력할 수 있어야 함", "퇴직자는 로그인 못 하게 막아줘"])
        self.assertEqual([r["ok"] for r in rows], [True, True, False])

    def test_lint_flags_unconverted_lines(self):
        from types import SimpleNamespace

        from .drafting import lint, styled
        from .style import Profile
        it = SimpleNamespace(name="권한", definition="", suggested_detail="",
                             detail="○ 결재선을 지정하여야 함\n○ 권한 없는 사람은 못 보게\n○ 엑셀로 뽑아줘")
        w = [x for x in lint(it, []) if x.startswith("말투")]
        self.assertEqual(w, ["말투 정리 안 된 문장: '권한 없는 사람은 못 보게'", "말투 정리 안 된 문장: '엑셀로 뽑아줘'"])
        self.assertEqual(styled("통계를 표출하는 화면을 제공하여야 함", Profile(prefer={"표출": "표시"})),
                         "통계를 표시하는 화면을 제공하여야 함")

    def test_endings(self):
        from .drafting import convert
        from .style import Profile
        text = "결재 올리면 폰으로 알림 가게 해줘\n그룹웨어 연동"
        want = {
            "할 것": ["결재 상신 시 모바일로 알림을 발송할 것", "그룹웨어와 연계할 것"],
            "하여야 한다": ["결재 상신 시 모바일로 알림을 발송하여야 한다", "그룹웨어와 연계하여야 한다"],
            "명사형": ["결재 상신 시 모바일로 알림 발송", "그룹웨어 연계"],
        }
        for ending, sentences in want.items():
            p = Profile(ending=ending, prefer={"연동": "연계"})
            self.assertEqual([r["sentence"] for r in convert(text, p)], sentences, ending)


STYLE_DOC = (
    "│ 요구사항 분류 │ 기능 요구사항 │ 요구사항 고유번호 │ FUN-001 │ 요구사항 이름 │ 전자결재 개선 │ "
    "요구사항 상세설명 │ 정의 │ 전자결재 개선 │ 세부내용 │ ￮ 결재선 지정 - 결재선을 지정할 수 있도록 개선하여야 함 "
    "￮ 모바일 결재 - 모바일에서 결재 상신이 가능하도록 개선하여야 함 - 그룹웨어와 연계하여 결재 알림을 발송하여야 함 │ 산출정보 │ 설계서\n"
    "│ 요구사항 분류 │ 인터페이스 요구사항 │ 요구사항 고유번호 │ INR-001 │ 요구사항 이름 │ 연계 │ "
    "요구사항 상세설명 │ 정의 │ 연계 │ 세부내용 │ ￮ 그룹웨어와 연계하여야 함 - 연계 방식은 공사와 협의하여 결정하여야 함 │ 산출정보 │ 인터페이스 설계서\n"
)


class StyleDocMixin(StaffMixin):
    """STYLE_DOC 제안요청서를 문체 기준으로 등록"""
    def setUp(self):
        super().setUp()
        import tempfile
        it = {"bidNtceNo": "R26BK00000099", "bidNtceOrd": "000", "bidNtceNm": "OO 업무지원시스템 개선",
              "ntceInsttNm": "OO공사", "dminsttNm": "OO공사", "bidNtceDt": "2026-05-01 09:00:00"}
        n, _ = store.upsert_notice(Source.G2B_BID, store.g2b_fields(Source.G2B_BID, it), it)
        store.assign_project(n)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "원본").mkdir(); (folder / "텍스트").mkdir()
            (folder / "원본" / "01_제안요청서.hwp").write_bytes(b"x")
            (folder / "텍스트" / "01_제안요청서.txt").write_text(STYLE_DOC, encoding="utf-8")
            for d in store.register_documents(n, folder):
                store.parse_document(d)
        self.ref = "notice:R26BK00000099"


class StyleProfileTests(StyleDocMixin, TestCase):
    def test_profile_learned(self):
        from . import style
        p = style.get(self.ref)
        self.assertEqual(p.prefix("SFR"), "FUN")
        self.assertEqual(p.prefix("SIR"), "INR")
        self.assertEqual(p.name_label, "요구사항 이름")
        self.assertEqual(p.bullet, "￮")
        self.assertEqual(p.ending, "하여야 함")
        self.assertEqual(p.self_term, "공사")
        hits = style.similar(p, "모바일 결재 상신")
        self.assertIn("모바일에서 결재 상신이 가능하도록 개선하여야 함", [h["sentence"] for h in hits])

    def test_styled_draft(self):
        from .models import Draft
        self.assertEqual(self.client.get("/convert/").status_code, 404)  # 말투 변환 화면은 없앰 (초안 안의 변환은 그대로)
        self.client.post("/drafts/new/", {"title": "초안", "system": "ERP", "memo": "", "style_ref": self.ref})
        d = Draft.objects.get()
        self.assertEqual(d.style_ref, self.ref)
        self.client.post(f"/drafts/{d.pk}/items/new/", {
            "category": "SFR", "name": "모바일 결재", "actions": "결재 올리면 폰으로 알림 가게 해줘", "integrations": "",
            "constraints": "", "definition": "", "problem": "", "users": "", "detail": "", "output": ""})
        r = self.client.get(f"/drafts/{d.pk}/")
        self.assertContains(r, "FUN-001")
        self.assertContains(r, "요구사항 이름")
        self.assertContains(r, "￮ 결재 상신 시 모바일로 알림을 발송하여야 함")
        r = self.client.get(f"/drafts/{d.pk}/items/{d.items.get().pk}/")
        self.assertEqual(r.status_code, 200)


class AutofillTests(StyleDocMixin, TestCase):
    """필수값(분류·이름)을 넣으면 정의·산출정보·세부내용 자동 완성"""
    def setUp(self):
        super().setUp()
        from .models import Draft
        self.draft = Draft.objects.create(title="초안", owner=self.user, style_ref=self.ref)
        self.url = f"/drafts/{self.draft.pk}/autofill/"

    def test_similar_requirement_when_only_name(self):
        r = self.client.post(self.url, {"category": "SFR", "name": "전자결재"}).json()
        self.assertEqual(r["source"]["kind"], "similar")
        self.assertEqual(r["source"]["req_id"], "FUN-001")
        self.assertIn("￮ 결재선 지정", r["detail"])
        self.assertTrue(r["definition"])
        self.assertEqual(r["output"], "설계서")  # 문체 기준에서 많이 쓴 산출정보
        self.assertNotIn("│", r["output"] + r["detail"])

    def test_converted_when_actions(self):
        r = self.client.post(self.url, {"category": "SFR", "name": "모바일 결재",
                                        "actions": "결재 올리면 폰으로 알림 가게 해줘"}).json()
        self.assertEqual(r["source"]["kind"], "converted")
        self.assertIn("￮ 결재 상신 시 모바일로 알림을 발송하여야 함", r["detail"])
        self.assertEqual(r["converted"], r["detail"])

    def test_candidates_checklist(self):
        # 하고 싶은 것을 써도 비슷한 요구사항 항목 목록은 같이 줌 (체크해서 넣기)
        r = self.client.post(self.url, {"category": "SFR", "name": "전자결재", "actions": "승인 처리"}).json()
        c = r["candidates"][0]
        self.assertEqual(c["req_id"], "FUN-001")
        self.assertEqual(c["org"], "OO공사")
        self.assertEqual(c["items"][0], "￮ 결재선 지정\n  - 결재선을 지정할 수 있도록 개선하여야 함")
        self.assertEqual(len(c["items"]), 2)

    def test_items_inside_other_requirements(self):
        from unittest import mock

        # 이름이 달라도 세부내용 안의 같은 기능 항목을 찾음 ('회의록 작성' → 'AI 업무지원' 안의 회의록 묶음)
        from types import SimpleNamespace

        from . import style
        detail = ("· [법무 지원 서비스]\n· 법령 변경 알림 기능 제공 - 변경 시 담당자 통보 [회의록 작성 지원 서비스]\n"
                  "· 회의 음성 수집 및 텍스트 변환 기능 제공 - STT 기반 텍스트 변환\n"
                  "· 회의록 문서작성 기능 제공 - 표준 회의록 양식 적용 문서생성 - 완성 회의록의 PDF 출력 기능 제공 [IP 신청 지원 서비스]\n"
                  "· IP 신규 신청 자동화 기능 제공")
        idx = SimpleNamespace(details=[detail, "· 회의록을 작성하여야 함"],
                              pool=SimpleNamespace(sentences=[("", "SFR-013", "생성형 AI 공통 업무지원", "AI 허브", "OO공사"),
                                                              ("", "QUR-002", "회의록 작성", "PMO", "XX공단")]))
        p = style.get(self.ref)
        with mock.patch.object(style, "_req_index", return_value=idx):
            got = drafting.similar_blocks(p, "회의록 작성", "SFR")
        self.assertEqual(len(got), 1)  # 이름이 같은 QUR-002 는 이름 검색이 찾음
        self.assertEqual(got[0]["req_id"], "SFR-013")
        self.assertTrue(got[0]["part"])
        self.assertEqual(got[0]["items"], [
            "￮ 회의 음성 수집 및 텍스트 변환 기능 제공\n  - STT 기반 텍스트 변환",
            "￮ 회의록 문서작성 기능 제공\n  - 표준 회의록 양식 적용 문서생성\n  - 완성 회의록의 PDF 출력 기능 제공",
        ])  # 묶음 제목 '[IP 신청 지원 서비스]'는 떼고, 다른 묶음(법령·IP)은 넣지 않음
        self.assertEqual(drafting.similar_blocks(p, "기능 관리"), [])  # 흔한 말만 있으면 찾지 않음

    def test_default_style_searches_whole_db(self):
        # 문체 기준이 없는 초안도 DB 전체에서 비슷한 요구사항을 찾음
        from .models import Draft
        d = Draft.objects.create(title="기본 문체 초안", owner=self.user, style_ref="")
        r = self.client.post(f"/drafts/{d.pk}/autofill/", {"category": "SFR", "name": "전자결재"}).json()
        self.assertEqual(r["source"]["kind"], "similar")
        self.assertIn("○ 결재선 지정", r["detail"])  # 기본 문체 글머리

    def test_bad_category_and_access(self):
        from django.contrib.auth.models import User

        from .models import Draft
        self.assertEqual(self.client.post(self.url, {"category": "XXX", "name": "전자결재"}).status_code, 200)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        other = Draft.objects.create(title="남의 초안", owner=User.objects.create_user("staff2", password="pw-test-only"))
        self.assertEqual(self.client.post(f"/drafts/{other.pk}/autofill/", {"name": "x"}).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.post(self.url, {"name": "x"}).status_code, 302)

    def _save(self, **kw):
        post = {"category": "SFR", "name": "모바일 결재", "actions": "", "integrations": "", "constraints": "",
                "definition": "", "problem": "", "users": "", "detail": "", "output": ""}
        post.update(kw)
        return self.client.post(f"/drafts/{self.draft.pk}/items/new/", post)

    def test_save_recomputes_only_auto_fields(self):
        # 화면이 이름만 보고 채운 세부내용(auto) → 저장 시 '하고 싶은 것' 기준으로 다시 계산
        self._save(actions="결재 올리면 폰으로 알림 가게 해줘", detail="￮ 예전 자동 문장", auto_fields="detail")
        self.assertIn("발송하여야 함", self.draft.items.get().detail)
        self.draft.items.all().delete()
        # 사람이 고친 칸(auto 아님)은 그대로
        self._save(actions="결재 올리면 폰으로 알림 가게 해줘", detail="￮ 직접 쓴 문장", auto_fields="definition,bogus")
        self.assertEqual(self.draft.items.get().detail, "￮ 직접 쓴 문장")

    def test_save_fills_empty_detail_from_similar(self):
        self._save(name="전자결재", auto_fields="definition,output,detail")
        it = self.draft.items.get()
        self.assertIn("결재선 지정", it.detail)
        self.assertEqual(it.output, "설계서")

    def test_save_records_detail_source(self):
        # 매핑(비슷한 요구사항) 우선, 못 찾으면 AI 보조 — 저장할 때 출처를 기록해 비율을 잼
        self._save(name="전자결재", auto_fields="definition,output,detail")
        self.assertEqual(self.draft.items.get().assist, "similar")
        self.draft.items.all().delete()
        self._save(actions="결재 올리면 폰으로 알림 가게 해줘", auto_fields="detail")
        self.assertEqual(self.draft.items.get().assist, "converted")
        self.draft.items.all().delete()
        self._save(detail="￮ 직접 쓴 문장")
        self.assertEqual(self.draft.items.get().assist, "manual")
        self.draft.items.all().delete()
        # AI 문장을 넣었으면 자동 완성 출처보다 'ai' 가 우선, 초안 화면에 확인 표시 (인쇄·복사에서는 빠짐)
        self._save(name="전자결재", detail="￮ AI가 쓴 문장", auto_fields="definition,output,detail", assist="ai")
        it = self.draft.items.get()
        self.assertEqual(it.assist, "ai")
        r = self.client.get(f"/drafts/{self.draft.pk}/")
        self.assertContains(r, 'class="warn noprint">FUN-001: 세부내용에 로컬 AI가 쓴 문장')  # 문체 기준의 고유번호
        # 화면이 보낸 엉뚱한 값은 무시, 세부내용이 비면 출처 없음
        self.draft.items.all().delete()
        self._save(detail="￮ 직접 쓴 문장", assist="bogus")
        self.assertEqual(self.draft.items.get().assist, "manual")
        self.assertEqual(drafting.detail_source("  ", "ai"), "")

    def test_assist_stats_command(self):
        from io import StringIO

        from django.core.management import call_command
        self._save(name="전자결재", auto_fields="definition,output,detail")
        self._save(name="회의록 요약", detail="￮ AI 문장", assist="ai")
        out = StringIO()
        call_command("assist_stats", stdout=out)
        text = out.getvalue()
        self.assertIn("요구사항 2개", text)
        self.assertIn("AI 보조 비율: 50.0%", text)
        self.assertIn("회의록 요약", text)

    def test_required_marks(self):
        r = self.client.get(f"/drafts/{self.draft.pk}/items/new/")
        html = r.content.decode()
        for fid in ("id_category", "id_name"):
            label = html.split(f'<label for="{fid}">', 1)[1].split("</label>", 1)[0]
            self.assertIn('class="req"', label, fid)
        label = html.split('<label for="id_definition">', 1)[1].split("</label>", 1)[0]
        self.assertNotIn('class="req"', label)
        self.assertContains(r, 'name="auto_fields"')
        self.assertContains(r, "autofill.js")
        r = self.client.get("/drafts/new/")
        self.assertIn('class="req"', r.content.decode().split('<label for="id_title">', 1)[1].split("</label>", 1)[0])


class ProjectPageTests(StyleDocMixin, TestCase):
    def test_requirement_in_rfp_form(self):
        from .models import Project, Requirement
        p = Project.objects.get()
        r = self.client.get(f"/projects/{p.pk}/")
        req = Requirement.objects.get(req_id="FUN-001")
        self.assertContains(r, f'id="req-{req.pk}-form" class="req-form" hidden')
        self.assertContains(r, '<td class="label">요구사항 이름</td>')  # 원래 제안요청서의 라벨
        self.assertContains(r, '<div class="item">￮ 결재선 지정</div>')  # 원래 글머리
        self.assertContains(r, '<div class="sub">- 결재선을 지정할 수 있도록 개선하여야 함</div>')
        self.assertContains(r, "2개 항목 보기")



class ExtractSniffAndLayoutTests(TestCase):
    def test_hwpx_extension_with_ole_content_goes_to_hwp_reader(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from .docs import extract
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "제안요청서.hwpx"
            f.write_bytes(bytes([0xD0, 0xCF, 0x11, 0xE0]) + b"x" * 20)
            with mock.patch.object(extract, "hwp_to_text", return_value="HWP") as hwp, \
                    mock.patch.object(extract, "hwpx_to_text", return_value="HWPX"):
                self.assertEqual(extract.extract_file(f), "HWP")
                hwp.assert_called_once()

    def test_stray_mention_does_not_force_layout_a(self):
        from .docs import reqparse
        nl = chr(10)
        rows = nl.join(
            f"│ 요구사항 고유번호 │ MAR-{i:03d} │ 요구사항 명칭 │ 항목{i} │ 분류 │ 유지관리 │ 세부 내용 │ ① 내용{i}"
            for i in range(1, 4))
        text = "│ 요구사항 분류 │ 안내" + nl + rows
        self.assertEqual([r["요구사항ID"] for r in reqparse.parse(text)], ["MAR-001", "MAR-002", "MAR-003"])


class StaffingBizTypeTests(TestCase):
    def test_staffing_titles_are_their_own_biz_type(self):
        from .classify import classify_biz_type
        for t in ("한전 ERP 구매자재 및 EDI 유지운영 인력지원", "(전문인력 상주) 2027년 전산장비 유지관리 용역"):
            self.assertEqual(classify_biz_type(t), "인력지원", t)
        self.assertEqual(classify_biz_type("통합정보시스템 유지관리 용역"), "유지보수·운영")


class ReqParseIdFirstLayoutTests(TestCase):
    """번호 칸이 행 맨 앞이고 '요구사항 분류'가 그 뒤에 오는 양식, 라벨·번호 표기 변형"""

    def rows(self, label, ids):
        return chr(10).join(
            f"│ {label} │ {i} │ 요구사항 명칭 │ 항목{n} │ 요구사항 분류 │ 수행 요구사항 │ 정의 │ 설명 │ 세부 내용 │ ○ 내용{n}"
            for n, i in enumerate(ids))

    def ids(self, text):
        from .docs import reqparse
        return [r["요구사항ID"] for r in reqparse.parse(text)]

    def test_two_digit_ids_with_id_first_row(self):
        self.assertEqual(self.ids(self.rows("요구사항 고유번호", ["MAR-01", "MAR-02"])), ["MAR-01", "MAR-02"])

    def test_label_without_space(self):
        self.assertEqual(self.ids(self.rows("요구사항번호", ["SFR-001", "SFR-002"])), ["SFR-001", "SFR-002"])

    def test_korean_prefix_id_in_layout_a(self):
        nl = chr(10)
        text = nl.join(f"│ 요구사항 분류 │ 공통 요구사항 │ 요구사항 번호 │ 기능-{i:03d}-공통 │ 요구사항 명칭 │ 항목 │ 세부 내용 │ ○ 내용"
                       for i in (1, 2))
        self.assertEqual(self.ids(text), ["기능-001-공통", "기능-002-공통"])
        # 분류는 번호 앞 칸 (A 양식)
        from .docs import reqparse
        self.assertEqual(reqparse.parse(text)[0]["분류"], "공통 요구사항")


class ReqParseMoreLayoutsTests(TestCase):
    def ids(self, text):
        from .docs import reqparse
        return [r["요구사항ID"] for r in reqparse.parse(text)]

    def test_plain_text_id_first(self):
        nl = chr(10)
        text = nl.join(["3. 상세 요구사항", "요구사항 고유번호 SFR-001", "요구사항 명칭 가", "요구사항 분류 총무", "정의 x", "세부 내용 ○ 하나",
                        "요구사항 번호 SFR-002", "요구사항 명칭 나", "세부 내용 ○ 둘",
                        "요구사항 ", "고유번호 SFR-003", "요구사항 명칭 다", "세부 내용 ○ 셋"])
        self.assertEqual(self.ids(text), ["SFR-001", "SFR-002", "SFR-003"])

    def test_id_cell_without_label(self):
        nl = chr(10)
        text = nl.join(f"│ SER-{i:03d} │ 요구사항 명 │ 이름{i} │ 응락수준 │ 필수 │ 요구사항 내용 │ ○ 내용" for i in (1, 2))
        self.assertEqual(self.ids(text), ["SER-001", "SER-002"])

    def test_id_cell_with_id_label(self):
        text = chr(10).join(f"│ ID │ SFR-{i:03d} │ 요구사항명 │ 이름{i} │ 요구사항 │ ○ 내용" for i in (1, 2))
        self.assertEqual(self.ids(text), ["SFR-001", "SFR-002"])

    def test_two_middle_codes(self):
        text = chr(10).join(f"│ 요구사항 분류 │ 제약사항 │ 요구사항 고유번호 │ COR-STD-STD-{i:02d} │ 요구사항 명칭 │ 이름 │ 세부 내용 │ ○ 내용" for i in (1, 2))
        self.assertEqual(self.ids(text), ["COR-STD-STD-01", "COR-STD-STD-02"])
