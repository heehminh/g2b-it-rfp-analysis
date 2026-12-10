from datetime import date

from django.test import TestCase

from . import glossary
from .models import Notice, Project, Source


class GlossaryTests(TestCase):
    def terms(self, text):
        return glossary.find_terms(text, glossary.compile_terms(glossary.load_terms(".")))

    def test_new_terms(self):
        self.assertIn("RAG", self.terms("RAG 기반 지식검색 구축"))
        self.assertIn("피지컬 AI", self.terms("피지컬AI 실증"))
        self.assertIn("RAG", self.terms("검색증강생성(RAG) 도입"))

    def test_ascii_alias_needs_word_boundary(self):
        self.assertNotIn("RAG", self.terms("storage fragment 도입"))
        self.assertNotIn("인공지능", self.terms("MAIN 시스템"))

    def test_counts_projects_not_mentions(self):
        p = Project.objects.create(key="k", name="RAG 챗봇 구축", first_seen=date(2026, 3, 5))
        Notice.objects.create(source=Source.MANUAL, notice_no="1", title="RAG RAG 재공고", project=p)
        r = {t: (n, per) for t, _c, n, per in glossary.keyword_trend(".")}
        self.assertEqual(r["RAG"], (1, {"2026-03": 1}))
        self.assertEqual(r["챗봇"][0], 1)


class KeepCopyTests(TestCase):
    """보안 프로그램이 .csv 를 지워도 사본(.csv.bak)으로 되살림 (2026-12-10 RFP_수집목록.csv 가 지워짐)"""

    def test_guard_backs_up_follows_edits_and_restores(self):
        import tempfile
        from pathlib import Path

        from . import keepcopy
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "목록.csv")
            bak = keepcopy.backup_path(path)
            self.assertEqual(bak.name, "목록.csv.bak")
            self.assertFalse(keepcopy.guard(path))          # 둘 다 없음
            path.write_text("a,b\n", encoding="utf-8")
            self.assertTrue(keepcopy.guard(path))
            self.assertEqual(bak.read_text(encoding="utf-8"), "a,b\n")
            path.write_text("a,b\nc,d\n", encoding="utf-8")  # 고치면 사본도 따라감
            keepcopy.guard(path)
            self.assertEqual(bak.read_text(encoding="utf-8"), "a,b\nc,d\n")
            path.unlink()                                    # 지워지면 되살림
            self.assertTrue(keepcopy.guard(path))
            self.assertEqual(path.read_text(encoding="utf-8"), "a,b\nc,d\n")

    def test_glossary_csv_restored_from_backup(self):
        import tempfile
        from pathlib import Path

        from . import keepcopy
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / glossary.CSV_PATH
            path.parent.mkdir(parents=True)
            keepcopy.backup_path(path).write_text("새용어테스트,별칭테스트,기타\n", encoding="utf-8-sig")
            names = [t for t, _, _ in glossary.load_terms(tmp)]
            self.assertIn("새용어테스트", names)
            self.assertTrue(path.exists())
