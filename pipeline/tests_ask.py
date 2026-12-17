"""AI 에게 묻기 (/ask/) — Ollama 는 부르지 않고 흉내만 냄"""
import json
from datetime import date
from unittest import mock

from django.test import TestCase

from . import ask, llm
from .models import HotTerm, NewsArticle
from .sources import news
from .tests import StaffMixin


def fake_stream(pieces, tokens=7):
    def run(messages, model=None, **kw):
        fake_stream.last = messages
        yield from pieces
        yield {"stats": {"tokens": tokens, "seconds": 1.0}}
    return run


def events(resp) -> list[dict]:
    return [json.loads(ln) for ln in b"".join(resp.streaming_content).decode("utf-8").splitlines() if ln.strip()]


class FindTermTests(TestCase):
    def setUp(self):
        HotTerm.objects.create(name="RAG", aliases="RAG|검색증강생성", status=HotTerm.Status.APPROVED)
        HotTerm.objects.create(name="AI 에이전트", status=HotTerm.Status.APPROVED)
        HotTerm.objects.create(name="MOU", status=HotTerm.Status.IGNORED)

    def test_alias_and_longest(self):
        self.assertEqual(ask.find_term("검색증강생성이 뭐야?").name, "RAG")
        self.assertEqual(ask.find_term("rag 설명해줘").name, "RAG")
        self.assertEqual(ask.find_term("AI 에이전트가 뭐예요").name, "AI 에이전트")
        self.assertIsNone(ask.find_term("MOU 가 뭐야"))          # 제외한 용어는 찾지 않음
        self.assertIsNone(ask.find_term("storage 는?"))          # 영문 낱말 안의 rag 는 다른 말

    def test_rfp_rows_reused_for_an_hour(self):
        from django.core.cache import cache
        from . import hotterms
        cache.delete("ask:rfp_rows")
        self.addCleanup(cache.delete, "ask:rfp_rows")
        with mock.patch.object(hotterms, "find_in_rfps_cached", return_value=[{"term": "RAG", "projects": [], "n_projects": 3}]) as f:
            h = HotTerm.objects.get(name="RAG")
            self.assertIn("사업 수: 3건", ask.context_for(h)[0])
            ask.context_for(h)
        self.assertEqual(f.call_count, 1)

    def test_unsupported_numbers(self):
        ctx = "용어: RAG\n사업 수: 12건"
        self.assertEqual(ask.unsupported_lines("12건에 나옵니다. 시장이 30% 컸습니다.", ctx), ["시장이 30% 컸습니다."])
        self.assertEqual(ask.unsupported_lines("숫자 없는 답입니다.", ctx), [])


class AskViewTests(StaffMixin, TestCase):
    def setUp(self):
        super().setUp()
        HotTerm.objects.create(name="RAG", status=HotTerm.Status.APPROVED, definition="검색해 찾은 문서를 근거로 답을 만드는 방식.")
        NewsArticle.objects.create(title="공공 RAG 도입 늘어", desc="기관들이 RAG 챗봇을 도입", link="https://n/1",
                                   title_key="공공rag", source=news.GOOGLE, press="IT신문", day=date.today())

    def test_page(self):
        r = self.client.get("/ask/")
        self.assertContains(r, "AI 에게 묻기")
        self.assertContains(r, 'aria-current="page">AI 에게 묻기')

    def test_login_and_post_required(self):
        self.assertEqual(self.client.get("/ask/run/").status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.get("/ask/").status_code, 302)

    def test_validation(self):
        self.assertEqual(self.client.post("/ask/run/", {"q": " "}).status_code, 400)
        self.assertEqual(self.client.post("/ask/run/", {"q": "가" * (ask.MAX_QUESTION + 1)}).status_code, 400)
        with mock.patch.object(llm, "available", return_value=False):
            self.assertEqual(self.client.post("/ask/run/", {"q": "RAG?"}).status_code, 503)

    @mock.patch.object(llm, "available", return_value=True)
    def test_term_grounded(self, _a):
        with mock.patch.object(ask, "stream_chat", fake_stream(["RAG 는 ", "검색 기반 방식입니다. ", "시장 규모는 99조입니다."])):
            evs = events(self.client.post("/ask/run/", {"q": "RAG 가 뭐야?", "mode": "term"}))
        meta = evs[0]["meta"]
        self.assertTrue(meta["grounded"])
        self.assertEqual(meta["term"], "RAG")
        self.assertEqual(meta["sources"]["articles"][0]["title"], "공공 RAG 도입 늘어")
        self.assertIn("검색해 찾은 문서", fake_stream.last[1]["content"])      # 근거가 모델에 들어감
        self.assertEqual("".join(e.get("text", "") for e in evs), "RAG 는 검색 기반 방식입니다. 시장 규모는 99조입니다.")
        self.assertEqual(next(e for e in evs if "check" in e)["check"]["unsupported"], ["시장 규모는 99조입니다."])
        self.assertIn("done", evs[-1])

    @mock.patch.object(llm, "available", return_value=True)
    def test_term_unknown_is_flagged(self, _a):
        with mock.patch.object(ask, "stream_chat", fake_stream(["모르는 용어입니다."])):
            evs = events(self.client.post("/ask/run/", {"q": "쿠버네티스가 뭐야?"}))
        self.assertFalse(evs[0]["meta"]["grounded"])
        self.assertIsNone(evs[0]["meta"]["sources"])
        self.assertIn("일반 지식", fake_stream.last[0]["content"])

    @mock.patch.object(llm, "available", return_value=True)
    def test_ollama_error_mid_stream(self, _a):
        def boom(*a, **kw):
            yield "앞부분"
            raise llm.OllamaError("Ollama 에 연결하지 못했습니다")
        with mock.patch.object(ask, "stream_chat", boom):
            evs = events(self.client.post("/ask/run/", {"q": "RAG?"}))
        self.assertEqual(evs[-1], {"error": "Ollama 에 연결하지 못했습니다"})

    @mock.patch.object(llm, "available", return_value=True)
    def test_draft_mode(self, _a):
        out = {"sentence": "결재 상신 시 모바일 알림을 발송하여야 함", "fallback": False, "ending_ok": True,
               "examples": [{"sentence": "예시 문장", "title": "사업", "org": "기관"}]}
        with mock.patch.object(llm, "write", return_value=out) as w:
            evs = events(self.client.post("/ask/run/", {"q": "폰으로 결재 알림 가게", "mode": "draft"}))
        self.assertEqual(w.call_args[0][0], "폰으로 결재 알림 가게")
        self.assertEqual(evs[1]["draft"]["sentence"], out["sentence"])
        self.assertEqual(evs[0]["meta"]["mode"], "draft")
