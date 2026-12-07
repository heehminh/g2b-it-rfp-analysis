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
