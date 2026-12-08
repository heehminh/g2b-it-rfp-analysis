"""로컬 AI(llm)·의미 검색 색인(vectors) — Ollama 는 부르지 않고 흉내만 냄"""
import tempfile
from datetime import date
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings

from . import llm, report, style, vectors
from .models import Report, Requirement
from .tests import StyleDocMixin
from .tests_report import make_project


def fake_vec(text: str) -> list[float]:
    """글자 몇 개로 만든 흉내 임베딩 (같은 낱말이 있으면 가까움)"""
    keys = ["결재", "알림", "모바일", "엑셀", "인사", "급여"]
    return [float(k in text) for k in keys] + [0.01]


class VectorIndexTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = override_settings(VECTOR_DB=Path(tmp.name) / "v.sqlite3")
        p.enable()
        self.addCleanup(p.disable)
        vectors._CACHE["key"] = None
        make_project("결재사업", date(2026, 11, 1), fields=("ERP",), reqs=["전자결재 모바일 알림", "인사 발령"])
        make_project("급여사업", date(2025, 3, 1), fields=("경영지원",), reqs=["급여 명세 엑셀"])

    def build(self):
        new, stale = vectors.plan()
        reqs = list(vectors.wanted_queryset().filter(pk__in=new).select_related("project", "document__notice"))
        vectors.add(reqs, [fake_vec(vectors.text_of(r)) for r in reqs])

    def test_add_search_where_and_plan(self):
        self.assertEqual(vectors.count(), 0)
        self.build()
        self.assertEqual(vectors.count(), 3)
        self.assertEqual(vectors.plan(), ([], []))
        r = Requirement.objects.first()
        Requirement.objects.create(document=r.document, project=r.project, seq=9, req_id="SFR-009", name="", definition="")
        self.assertEqual(vectors.plan(), ([], []))  # 글이 없는 요구사항은 넣을 대상이 아님
        hits = vectors.search(fake_vec("결재 알림"), k=2)
        self.assertEqual(hits[0]["name"], "전자결재 모바일 알림")
        self.assertEqual((hits[0]["field"], hits[0]["month"]), ("ERP", 202611))
        self.assertEqual([h["name"] for h in vectors.search(fake_vec("결재"), k=5, where={"field": "경영지원"})],
                         ["급여 명세 엑셀"])
        self.assertEqual(len(vectors.search(fake_vec("결재"), k=5, where={"month": {"$gte": 202601}})), 2)

    def test_reparsed_rows_are_replaced(self):
        self.build()
        old = Requirement.objects.get(name="인사 발령")
        old_pk = old.pk
        old.delete()
        new, stale = vectors.plan()
        self.assertEqual((new, stale), ([], [old_pk]))
        vectors.delete(stale)
        self.assertEqual(vectors.count(), 2)

    @mock.patch.object(llm, "available", return_value=True)
    def test_command_resumes_and_skips_when_ollama_off(self, _):
        with mock.patch.object(llm, "embed", side_effect=lambda ts: [fake_vec(t) for t in ts]):
            call_command("embed_requirements", "--limit", "2", "--batch", "1", stdout=mock.MagicMock())
            self.assertEqual(vectors.count(), 2)
            call_command("embed_requirements", stdout=mock.MagicMock())
            self.assertEqual(vectors.count(), 3)
        Requirement.objects.create(document=Requirement.objects.first().document,
                                   project=Requirement.objects.first().project, seq=9, req_id="SFR-009", name="새것")
        with mock.patch.object(llm, "available", return_value=False), mock.patch.object(llm, "embed") as emb:
            call_command("embed_requirements", stdout=mock.MagicMock())
            emb.assert_not_called()


class ToneTests(TestCase):
    def test_fit_tone_uses_reference_ending_and_words(self):
        p = style.Profile(ending="할 것", prefer={"연동": "연계"})
        self.assertEqual(llm.fit_tone("결재 문서를 그룹웨어와 연동해야 한다.", p), "결재 문서를 그룹웨어와 연계할 것")
        self.assertEqual(llm.fit_tone("알림을 발송하여야 함", style.Profile()), "알림을 발송하여야 함")
        self.assertEqual(llm.fit_tone("알림을 발송합니다", style.Profile()), "알림을 발송하여야 함")

    def test_disabled_in_tests(self):
        self.assertFalse(llm.available())
        with self.assertRaises(llm.OllamaError):
            llm.embed(["x"])

    @mock.patch.object(llm, "examples", return_value=[])
    def test_write_falls_back_to_rules_when_ai_tone_is_wrong(self, _):
        p = style.Profile()
        with mock.patch.object(llm, "chat", return_value="결재 시 알림이 가면 좋겠습니다"):
            r = llm.write("결재 올리면 폰으로 알림 가게 해줘", p)
        self.assertTrue(r["fallback"])
        self.assertEqual(r["sentence"], "결재 상신 시 모바일로 알림을 발송하여야 함")
        with mock.patch.object(llm, "chat", return_value="- 결재 상신 시 모바일 알림을 발송해야 합니다."):
            r = llm.write("결재 알림", p)
        self.assertEqual((r["sentence"], r["fallback"], r["ending_ok"]), ("결재 상신 시 모바일 알림을 발송하여야 함", False, True))

    def test_prompt_carries_tone_examples_and_self_term(self):
        msgs = llm.build_messages("알림", [{"sentence": "내용 문장"}], "하여야 함",
                                  style.Profile(self_term="공사"), [{"sentence": "말투 문장"}])
        self.assertIn("'공사'", msgs[0]["content"])
        self.assertIn("말투 예시:\n- 말투 문장", msgs[1]["content"])
        self.assertIn("내용 예시:\n- 내용 문장", msgs[1]["content"])


class ReportAiTests(TestCase):
    def test_lines_with_numbers_not_in_facts_are_dropped(self):
        out, dropped = llm.parse_report(
            "요약: '대시보드'가 5개 사업에 새로 나타남\n"
            "**요약:** 전체의 73%가 클라우드 전환을 요구함\n"
            "- 검토: '대시보드 조회' 요구사항 반영 검토 필요\n"
            "설명 문장은 버림", allowed={"5"})
        self.assertEqual(out["summary"], ["'대시보드'가 5개 사업에 새로 나타남"])
        self.assertEqual(out["add"], ["'대시보드 조회' 요구사항 반영 검토 필요"])
        self.assertEqual(dropped, ["전체의 73%가 클라우드 전환을 요구함"])

    def test_polite_endings_become_report_style(self):
        out, _ = llm.parse_report("요약: 'AI'가 늘어났습니다. 비중이 높습니다\n검토: 'RAG' 요구사항을 검토해야 합니다", set())
        self.assertEqual(out["summary"], ["'AI'가 늘어남", "비중이 높음"])
        self.assertEqual(out["add"], ["'RAG' 요구사항 검토 필요"])
        self.assertEqual(llm.gaejosik("증가했습니다"), "증가함")
        self.assertEqual(llm.gaejosik("키워드입니다"), "키워드임")

    def test_unknown_keywords_and_made_up_examples_are_removed(self):
        src = "새로 나온 말: '대시보드' 0→3개 사업\n- [대시보드] 역할별 대시보드: 맞춤형 대시보드 제공"
        out, dropped = llm.parse_report(
            "요약: '블록체인'이 늘어남\n검토: '대시보드' 요구사항(예: 지어낸 기능) 반영 검토 필요\n"
            "검토: '대시보드' 요구사항(예: 역할별 대시보드) 반영 검토 필요", {"0", "3"}, src)
        self.assertEqual(out["summary"], [])
        self.assertEqual(out["add"], ["'대시보드' 요구사항 반영 검토 필요", "'대시보드' 요구사항(예: 역할별 대시보드) 반영 검토 필요"])
        self.assertEqual(dropped, ["'블록체인'이 늘어남"])

    def make(self):
        for i in range(2):
            make_project(f"이전{i}", date(2026, 7, 1 + i), reqs=["챗봇 상담"])
        for i in range(3):
            make_project(f"최근{i}", date(2026, 11, 1 + i), reqs=["대시보드 조회"])
        return Report.objects.create(month="2026-11", data=report.build("2026-11", months=3))

    @mock.patch.object(llm, "available", return_value=True)
    def test_add_ai_saves_and_page_shows_it(self, _):
        obj = self.make()
        facts, _ = llm.report_facts(obj.data["keywords"])
        self.assertIn("'대시보드'", facts)
        with mock.patch.object(llm, "chat", return_value="요약: '대시보드'가 새로 나타남\n점검: '상담' 요구사항 유지 여부 확인"):
            self.assertTrue(report.add_ai(obj))
        ai = Report.objects.get(month="2026-11").data["ai"]
        self.assertEqual((ai["summary"], ai["check"]), (["'대시보드'가 새로 나타남"], ["'상담' 요구사항 유지 여부 확인"]))
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_user("u", password="x"))
        self.assertContains(self.client.get("/report/?month=2026-11"), "AI 해설")

    def test_monthly_report_is_made_even_when_ai_fails(self):
        with mock.patch.object(llm, "available", return_value=True), \
                mock.patch.object(llm, "report_ai", side_effect=llm.OllamaError("꺼짐")) as ai:
            obj = report.ensure_monthly(date(2026, 12, 2))
        self.assertIsNotNone(obj)
        ai.assert_called_once()
        self.assertNotIn("ai", Report.objects.get(month="2026-11").data)


class AiPolishViewTests(StyleDocMixin, TestCase):
    """초안 화면의 'AI로 다듬기' (Ollama 는 흉내)"""

    def setUp(self):
        super().setUp()
        from .models import Draft
        self.draft = Draft.objects.create(title="초안", owner=self.user, style_ref=self.ref)
        self.url = f"/drafts/{self.draft.pk}/ai-polish/"

    def test_button_only_when_enabled(self):
        page = f"/drafts/{self.draft.pk}/items/new/"
        self.assertNotContains(self.client.get(page), "AI로 다듬기")
        with override_settings(LLM_ENABLED=True):
            self.assertContains(self.client.get(page), "ai-polish.js")

    @mock.patch.object(llm, "available", return_value=True)
    @mock.patch.object(llm, "examples", return_value=[{"sentence": "결재 알림을 발송하여야 함", "title": "OO 사업",
                                                       "org": "OO공사", "name": "결재", "score": 0.8}])
    def test_each_line_is_written_in_reference_tone(self, *_):
        with mock.patch.object(llm, "chat", return_value="결재 상신 시 모바일 알림을 발송해야 합니다."):
            r = self.client.post(self.url, {"actions": "결재 올리면 폰으로 알림\n엑셀로 내려받기", "constraints": ""})
        d = r.json()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(d["rows"]), 2)
        self.assertEqual(d["rows"][0]["sentence"], "결재 상신 시 모바일 알림을 발송하여야 함")
        self.assertEqual(d["rows"][0]["example"]["org"], "OO공사")
        self.assertEqual(d["bullet"], style.get(self.ref).bullet)

    def test_errors(self):
        self.assertEqual(self.client.post(self.url, {"actions": " "}).status_code, 400)
        with mock.patch.object(llm, "available", return_value=False):
            self.assertEqual(self.client.post(self.url, {"actions": "결재 알림"}).status_code, 503)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        from django.contrib.auth.models import User
        from .models import Draft
        other = Draft.objects.create(title="남의 초안", owner=User.objects.create_user("x2", password="pw-test-only"))
        self.assertEqual(self.client.post(f"/drafts/{other.pk}/ai-polish/", {"actions": "x"}).status_code, 404)
