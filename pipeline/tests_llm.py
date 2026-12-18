"""로컬 AI(llm)·의미 검색 색인(vectors) — Ollama 는 부르지 않고 흉내만 냄"""
import json
import tempfile
from datetime import date
from pathlib import Path
from unittest import mock

from django.conf import settings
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
        self.assertIn("말투 예시:\n- 말투 문장", msgs[0]["content"])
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
        self.assertEqual(dropped, [{"text": "전체의 73%가 클라우드 전환을 요구함", "why": "집계에 없는 숫자(73)"}])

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
        self.assertEqual(dropped, [{"text": "'블록체인'이 늘어남", "why": "집계에 없는 키워드(블록체인)"}])

    KW = {"months": 3, "window": ["2026-10", "2026-12"], "prev_window": ["2026-07", "2026-09"],
          "projects": 288, "prev_projects": 465, "enough": True,
          "summary": ["비중이 줄어든 키워드는 DB 등입니다."],
          "watch": [{"k": "GEO", "prev": 1, "cur": 2, "share_prev": 0, "share_cur": 1},
                    {"k": "PQC", "prev": 0, "cur": 1, "share_prev": 0, "share_cur": 0}],
          "new": [{"k": "인증서", "prev": 0, "cur": 8, "share_prev": 0, "share_cur": 3,
                   "examples": [{"req": "도메인·인증서 구성"}]}],
          "up": [{"k": "알림", "prev": 33, "cur": 36, "share_prev": 7, "share_cur": 12}],
          # 사업 수는 늘었지만 비중은 줄어듦 (직전 구간 표본이 더 작을 때) → 줄어든 것
          "down": [{"k": "전자결재", "prev": 13, "cur": 14, "share_prev": 13, "share_cur": 3},
                   {"k": "DB", "prev": 39, "cur": 16, "share_prev": 8, "share_cur": 6,
                    "examples": [{"req": "DB 이중화"}]}],
          "gone": [{"k": "협업", "prev": 11, "cur": 0, "share_prev": 2, "share_cur": 0}]}

    def test_facts_split_rising_and_falling(self):
        facts, exs = llm.report_facts(self.KW)
        up, down = facts.split("[줄어든 것")
        self.assertIn("[늘어난 것", up)
        for k in ("'인증서'", "'알림'", "'GEO'"):
            self.assertIn(k, up)
        for k in ("'전자결재' 비중 13%→3% (줄어듦", "'DB'", "'협업'"):
            self.assertIn(k, down)
        self.assertNotIn("'전자결재'", up)
        self.assertNotIn("PQC", facts)        # 최근 1개 사업뿐인 동향 용어는 뺌
        self.assertNotIn("입니다", facts)     # build 의 서술문(늘어남·줄어듦이 섞임)은 넣지 않음
        self.assertIn("[DB, 줄어듦] DB 이중화", exs)
        self.assertEqual(llm.report_dirs(self.KW), {"up": {"GEO", "인증서", "알림"}, "down": {"전자결재", "DB", "협업"},
                                                    "sample": [{"288", "465"}]})

    def test_lines_with_wrong_direction_are_dropped(self):
        facts, exs = llm.report_facts(self.KW)
        out, dropped = llm.parse_report(
            "요약: 최근 3개월 사업 수가 465개에서 288개로 감소함\n"
            "요약: 사업 규모가 감소했으나 신규 키워드가 늘어남\n"
            "요약: '알림'·'전자결재' 등 기존 키워드 비중은 감소 추세임\n"
            "요약: '알림'은 늘고 '전자결재'는 줄어듦\n"
            "요약: '인증서'가 새로 나타남\n"
            "요약: 'DB' 요구사항이 늘어남\n"
            "요약: '전자결재' 비중이 줄어듦\n"
            "검토: 'DB' 관련 요구사항 반영 검토 필요\n"
            "검토: '인증서' 관련 요구사항(예: 도메인·인증서 구성) 반영 검토 필요\n"
            "검토: 데이터 관련 요구사항 반영 검토 필요\n"
            "점검: '알림' 요구사항이 아직 유효한지 확인 필요\n"
            "점검: '전자결재' 요구사항이 아직 유효한지 확인 필요",
            llm._nums(facts), facts + "\n" + exs, llm.report_dirs(self.KW))
        self.assertEqual(out["summary"], ["'알림'은 늘고 '전자결재'는 줄어듦", "'인증서'가 새로 나타남", "'전자결재' 비중이 줄어듦"])
        self.assertEqual(out["add"], ["'인증서' 관련 요구사항(예: 도메인·인증서 구성) 반영 검토 필요"])
        self.assertEqual(out["check"], ["'전자결재' 요구사항이 아직 유효한지 확인 필요"])
        self.assertEqual([d["why"] for d in dropped], ["분석한 사업 수(표본)를 동향으로 씀", "분석한 사업 수(표본)를 동향으로 씀",
            "늘어난 키워드(알림)를 줄어들었다고 씀",
            "줄어든 키워드(DB)를 늘어났다고 씀", "줄어든 키워드(DB)를 반영 검토로 씀",
            "검토 줄에 집계 키워드가 없음", "늘어난 키워드(알림)를 노후 점검으로 씀"])

    BUN = {"months": 3, "orgs": 120, "prev_orgs": 150, "projects": 288, "prev_projects": 465, "groups": [
        {"cat": "SFR", "label": "기능", "common": [], "falling": [],
         "rising": [{"k": "근태 관리", "sector": "행정·경영지원", "orgs": 6, "prev_orgs": 1, "share_cur": 5.0, "share_prev": 0.7, "diff": 4.3,
                     "examples": [{"req": "근태 신청 및 승인", "text": "출퇴근 기록"}]}]},
        {"cat": "SER", "label": "보안", "common": [],
         "rising": [{"k": "누출금지 대상정보", "orgs": 9, "prev_orgs": 2, "share_cur": 7.5, "share_prev": 1.3, "diff": 6.2,
                     "examples": [{"req": "누출금지 대상정보 보안", "text": "누출금지 정보 목록 관리"}]}],
         "falling": [{"k": "DB 접근제어 '솔루션'", "orgs": 2, "prev_orgs": 9, "share_cur": 1.7, "share_prev": 6.0, "diff": -4.3,
                      "examples": []}]}]}

    def test_facts_use_bundles_when_report_has_them(self):
        facts, exs = llm.report_facts(self.KW, bundles=self.BUN)
        up, down = facts.split("[줄어든 것")
        self.assertIn("기관 120곳(사업 288개)", facts)
        self.assertLess(up.index("'누출금지 대상정보'(보안) 넣은 기관 비중 1.3%→7.5% (늘어남, 기관 2→9곳)"), up.index("'근태 관리'"))
        self.assertIn("'근태 관리'(기능, 행정·경영지원 분야 위주) 넣은 기관 비중", up)
        self.assertIn("'GEO'", up)                     # 업계 동향 용어는 그대로
        self.assertNotIn("'인증서'", facts)            # 낱말 키워드는 묶음이 있으면 안 씀
        self.assertIn("'DB 접근제어 ’솔루션’'(보안)", down)
        self.assertIn("[누출금지 대상정보, 늘어남] 누출금지 대상정보 보안: 누출금지 정보 목록 관리", exs)
        dirs = llm.report_dirs(self.KW, bundles=self.BUN)
        self.assertEqual(dirs["up"], {"누출금지 대상정보", "근태 관리", "GEO"})
        self.assertEqual(dirs["down"], {"DB 접근제어 ’솔루션’"})
        out, dropped = llm.parse_report(
            "요약: 분석 기관 수가 150곳에서 120곳으로 감소함\n"
            "검토: '누출금지 대상정보' 관련 요구사항(예: 누출금지 대상정보 보안) 반영 검토 필요\n"
            "검토: 'DB 접근제어 ’솔루션’' 반영 검토 필요\n"
            "검토: '근태 관리' 요구사항(예: 출퇴근 기록) 반영 검토 필요\n"
            "점검: 'DB 접근제어 ’솔루션’' 요구사항(예: 출퇴근 기록) 300곳 확인 필요\n"
            "점검: 'DB 접근제어 ’솔루션’' 요구사항(예: 누출금지 대상정보, 늘어남] 누출금지 대상정보 보안: 누출금지 정보 목록 관리) 확인 필요",
            llm._nums(facts), facts + "\n" + exs, dirs)
        self.assertEqual(out["add"], ["'누출금지 대상정보' 관련 요구사항(예: 누출금지 대상정보 보안) 반영 검토 필요",
                                      "'근태 관리' 요구사항(예: 출퇴근 기록) 반영 검토 필요"])
        self.assertEqual(out["check"], ["'DB 접근제어 ’솔루션’' 요구사항 확인 필요"])   # 너무 긴 예시(본문)는 괄호를 지움
        self.assertEqual([d["why"] for d in dropped], ["분석한 사업 수(표본)를 동향으로 씀",
                                                       "줄어든 키워드(DB 접근제어 ’솔루션’)를 반영 검토로 씀",
                                                       "집계에 없는 숫자(300)"])
        out, _ = llm.parse_report("점검: 'DB 접근제어 ’솔루션’' 요구사항(예: 정보 목록 2000건) 확인 필요", set(),
                                  facts + "\n- [x] 정보 목록 2000건", dirs)
        self.assertEqual(out["check"], ["'DB 접근제어 ’솔루션’' 요구사항(예: 정보 목록 2000건) 확인 필요"])   # 실제 예시 속 숫자는 허용

    def test_old_dropped_lines_still_print(self):
        self.assertEqual(llm.dropped_text("옛 줄 5%"), "(집계에 없는 숫자) 옛 줄 5%")
        self.assertEqual(llm.dropped_text({"text": "줄", "why": "까닭"}), "(까닭) 줄")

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
        with mock.patch.object(llm, "chat", return_value="요약: '대시보드'가 새로 나타남\n점검: '상담' 요구사항 유지 여부 확인\n"
                                                          "검토: '상담' 요구사항 반영 검토 필요") as chat:
            self.assertTrue(report.add_ai(obj))
        self.assertEqual(chat.call_args.args[1], settings.REPORT_MODEL)
        ai = Report.objects.get(month="2026-11").data["ai"]
        self.assertEqual((ai["summary"], ai["check"]), (["'대시보드'가 새로 나타남"], ["'상담' 요구사항 유지 여부 확인"]))
        self.assertEqual(ai["dropped"], [{"text": "'상담' 요구사항 반영 검토 필요", "why": "줄어든 키워드(상담)를 반영 검토로 씀"}])
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_user("u", password="x"))
        page = self.client.get("/report/?month=2026-11")
        self.assertContains(page, "AI 해설")
        self.assertContains(page, "집계와 맞지 않아 뺀 문장 1개")
        self.assertContains(page, "줄어든 키워드(상담)를 반영 검토로 씀")

    def test_terms_ignored_after_making_are_left_out(self):
        from pipeline.models import HotTerm
        HotTerm.objects.create(name="GLOBAL", status=HotTerm.Status.IGNORED)
        data = {"keywords": {**self.KW, "watch": self.KW["watch"] + [
            {"k": "GLOBAL", "prev": 6, "cur": 10, "share_prev": 1, "share_cur": 3}]}}
        clean = report.without_ignored_watch(data)
        self.assertEqual([r["k"] for r in clean["keywords"]["watch"]], ["GEO", "PQC"])
        self.assertIn("GLOBAL", [r["k"] for r in data["keywords"]["watch"]])   # 저장본은 그대로
        with mock.patch.object(llm, "chat", return_value="요약: '인증서'가 새로 나타남") as chat:
            llm.report_ai(data, tries=1)
        self.assertNotIn("GLOBAL", chat.call_args.args[0][1]["content"])

    def test_monthly_report_is_made_even_when_ai_fails(self):
        with mock.patch.object(llm, "available", return_value=True), \
                mock.patch.object(llm, "report_ai", side_effect=llm.OllamaError("꺼짐")) as ai:
            obj = report.ensure_monthly(date(2026, 12, 2))
        self.assertIsNotNone(obj)
        ai.assert_called_once()
        self.assertNotIn("ai", Report.objects.get(month="2026-11").data)


class WriteManyTests(TestCase):
    def setUp(self):
        p = mock.patch.object(llm, "embed", side_effect=lambda ts: [[0.1] for _ in ts])
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(llm, "examples", return_value=[])
        q.start()
        self.addCleanup(q.stop)

    def test_each_line_in_order_with_rule_fallback(self):
        outs = iter(["결재 알림을 발송해야 합니다.", "", "", "엑셀로 다운로드하여야 함"])  # 빈 답은 한 번 더 씀
        with mock.patch.object(llm, "chat", side_effect=lambda *a, **k: next(outs)) as chat:
            rows = list(llm.write_many(["결재 알림", "결재 올리면 폰으로 알림 가게 해줘", "엑셀 다운로드"], style.Profile()))
        self.assertEqual(chat.call_count, 4)
        self.assertEqual([r["i"] for r in rows], [1, 2, 3])
        self.assertEqual(rows[1]["reason"], "content")
        self.assertEqual(rows[0]["sentence"], "결재 알림을 발송하여야 함")
        self.assertTrue(rows[1]["fallback"])  # 모델이 빈 답을 주면 규칙 기반 문장
        self.assertEqual(rows[1]["sentence"], "결재 상신 시 모바일로 알림을 발송하여야 함")

    def test_off_topic_answer_is_replaced(self):
        # 짧은 입력에 규칙 속 예시를 베낀 답 → 규칙 기반 문장으로
        with mock.patch.object(llm, "chat", return_value="알림을 발송되어야 함"):
            row = next(llm.write_many(["로그인할 때 OTP 인증 추가"], style.Profile()))
        self.assertTrue(row["fallback"] or not row["sentence"])
        self.assertNotIn("알림", row["sentence"])
        self.assertTrue(llm.on_topic("로그인 시 OTP 인증을 추가하여야 함", "로그인할 때 OTP 인증 추가"))
        self.assertFalse(llm.on_topic("알림을 발송되어야 함", "로그인할 때 OTP 인증 추가"))

    def test_subject_with_active_ending_becomes_passive(self):
        self.assertEqual(llm.fix_voice("결재 상신 시 모바일로 알림이 발송하여야 함"), "결재 상신 시 모바일로 알림이 발송되어야 함")
        self.assertEqual(llm.fix_voice("사용자가 조회하여야 함"), "사용자가 조회하여야 함")        # 하는 쪽이면 그대로
        self.assertEqual(llm.fix_voice("시스템 관리자가 승인하여야 함"), "시스템 관리자가 승인하여야 함")
        self.assertEqual(llm.fix_voice("알림을 발송하여야 함"), "알림을 발송하여야 함")

    def test_retry_once_when_content_is_rejected(self):
        outs = iter(["회의록이 완성되어야 함", "회의록 완성 시 PDF로 내보내기 기능을 제공하여야 함"])
        with mock.patch.object(llm, "chat", side_effect=lambda *a, **k: next(outs)) as chat:
            row = next(llm.write_many(["회의록 완성되면 pdf로 내보내기 기능"], style.Profile()))
        self.assertEqual(chat.call_count, 2)
        self.assertFalse(row["fallback"])
        self.assertEqual(row["sentence"], "회의록 완성 시 PDF로 내보내기 기능을 제공하여야 함")

    def test_noun_style_keeps_ai_passive_sentence(self):
        # 명사형 기준 문서: 모델이 '~되어야 함'으로 써도 규칙 문장으로 버리지 않고 명사형으로 맞춤
        p = style.Profile(ending="명사형")
        with mock.patch.object(llm, "chat", return_value="발주기관이 요구하는 회의록 문서작성 기능이 제공되어야 함"):
            row = next(llm.write_many(["회의록 문서작성 기능"], p))
        self.assertFalse(row["fallback"])
        self.assertEqual(row["sentence"], "회의록 문서작성 기능 제공")
        self.assertEqual(llm.fit_tone("회의 일시 및 참석자 정보가 자동으로 저장되어야 함", p), "회의 일시 및 참석자 정보 자동으로 저장")
        self.assertEqual(llm.fit_tone("평가 결과가 저장되어야 함", p), "평가 결과 저장")
        self.assertEqual(llm.fit_tone("평가 결과 저장되어야 함", p), "평가 결과 저장")  # '평가'의 '가'는 조사가 아님

    def test_fallback_reason_tone(self):
        p = style.Profile(ending="할 것")
        with mock.patch.object(llm, "_fallback", return_value="결재 알림을 발송할 것"),                 mock.patch.object(llm, "fit_tone", return_value="결재 알림을 발송하여야 함"),                 mock.patch.object(llm, "chat", return_value="결재 알림을 발송하여야 함"):
            row = next(llm.write_many(["결재 알림 발송"], p))
        self.assertTrue(row["fallback"])
        self.assertEqual(row["reason"], "tone")

    def test_answer_missing_the_main_action_is_replaced(self):
        t = "회의록 완성되면 pdf로 내보내기 기능"
        self.assertFalse(llm.on_topic("회의록이 완성되어야 함", t))                      # pdf 내보내기를 빠뜨림
        self.assertFalse(llm.on_topic("회의록이 완성되면 PDF 파일로 내보내되어야 함", t))  # 문법이 깨짐
        self.assertFalse(llm.on_topic("메타데이터가 생성되어야 함 및 표준 회의록 양식이 제공되어야 함으로써 초안 작성 가능",
                                      "메타데이터 만들고 표준 회의록 양식 줘서 초안 작성할 수 있게"))  # 끝맺음이 중간에
        self.assertTrue(llm.on_topic("회의록이 완성되면 PDF로 내보내기 기능을 제공하여야 함", t))
        self.assertTrue(llm.on_topic("개인정보를 마스킹하여 표시하여야 함", "개인정보는 마스킹해서 보여줘"))  # 표출↔표시
        self.assertTrue(llm.on_topic("ERP와 그룹웨어를 연계하여 결재 문서가 자동으로 전송되어야 함",
                                     "ERP랑 그룹웨어 연동해서 결재 문서 자동으로 넘어가게"))
        with mock.patch.object(llm, "chat", return_value="회의록이 완성되어야 함"):
            row = next(llm.write_many([t], style.Profile()))
        self.assertEqual((row["sentence"], row["fallback"]), ("회의록 완성 시 pdf로 내보내기 기능을 제공하여야 함", True))

    def test_tone_examples_go_to_system_prompt(self):
        msgs = llm.build_messages("알림", [{"sentence": "내용 문장"}], "하여야 함", style.Profile(),
                                  [{"sentence": "말투 문장"}])
        self.assertIn("말투 예시:\n- 말투 문장", msgs[0]["content"])
        self.assertNotIn("말투 문장", msgs[1]["content"])


class FastExampleTests(VectorIndexTests):
    def test_index_order_without_embedding_sentences(self):
        self.build()
        Requirement.objects.update(detail="○ 다른 요구사항 문장이 있음")
        Requirement.objects.filter(name="전자결재 모바일 알림").update(detail="○ 결재 알림을 발송하여야 함\n○ 알림 이력을 조회하여야 함\n○ 세 번째 문장도 있음")
        with mock.patch.object(llm, "embed") as emb:
            got = llm.fast_examples(fake_vec("결재 알림"), k=5)
            emb.assert_not_called()
        self.assertEqual([g["sentence"] for g in got][:2], ["결재 알림을 발송하여야 함", "알림 이력을 조회하여야 함"])
        self.assertEqual(len([g for g in got if g["name"] == "전자결재 모바일 알림"]), llm.FAST_PER_REQ)
        # 색인이 있으면 세부내용이 없어도 느린 글자 검색으로 가지 않음
        Requirement.objects.update(detail="")
        with mock.patch.object(llm, "candidates") as slow:
            self.assertEqual(llm.examples("결재 알림", style.Profile(), qvec=fake_vec("결재 알림")), [])
            slow.assert_not_called()
        self.assertEqual(style.ending_of("로그인 시 OTP 인증을 받아야 함"), "하여야 함")


class AiPolishViewTests(StyleDocMixin, TestCase):
    """초안 화면의 'AI로 다듬기' (Ollama 는 흉내)"""

    def setUp(self):
        super().setUp()
        from .models import Draft
        self.draft = Draft.objects.create(title="초안", owner=self.user, style_ref=self.ref)
        self.url = f"/drafts/{self.draft.pk}/ai-polish/"

    @mock.patch.object(llm, "available", return_value=True)
    def test_levels_follow_input_structure(self, _):
        with mock.patch.object(llm, "write_many", return_value=iter([])):
            r = self.client.post(self.url, {"actions": "회의록 작성 기능\n- 메타데이터 만들고\n- pdf로 내보내기",
                                            "constraints": "- 개인정보 암호화"})
            meta = json.loads(b"".join(r.streaming_content).decode().splitlines()[0])["meta"]
        self.assertEqual(meta["levels"], [0, 1, 1, 0])
        self.assertEqual(meta["sub_bullet"], style.get(self.ref).sub_bullet)

    def test_button_only_when_enabled(self):
        page = f"/drafts/{self.draft.pk}/items/new/"
        self.assertNotContains(self.client.get(page), "AI로 다듬기")
        with override_settings(LLM_ENABLED=True):
            self.assertContains(self.client.get(page), "ai-polish.js")

    @mock.patch.object(llm, "available", return_value=True)
    @mock.patch.object(llm, "examples", return_value=[{"sentence": "결재 알림을 발송하여야 함", "title": "OO 사업",
                                                       "org": "OO공사", "name": "결재", "score": 0.8}])
    def test_each_line_is_written_in_reference_tone(self, *_):
        # 줄마다 끝나는 대로 한 줄씩 보냄
        outs = iter(["결재 상신 시 모바일 알림을 발송해야 합니다.", "인사 발령 내역을 엑셀로 다운로드하여야 함"])
        with mock.patch.object(llm, "embed", side_effect=lambda ts: [[0.1] for _ in ts]), \
                mock.patch.object(llm, "chat", side_effect=lambda *a, **k: next(outs)):
            r = self.client.post(self.url, {"actions": "결재 올리면 폰으로 알림\n엑셀로 내려받기", "constraints": ""})
            msgs = [json.loads(l) for l in b"".join(r.streaming_content).decode().splitlines()]
        self.assertEqual(r["Content-Type"], "application/x-ndjson; charset=utf-8")
        self.assertEqual(msgs[0]["meta"]["n"], 2)
        self.assertEqual(msgs[0]["meta"]["bullet"], style.get(self.ref).bullet)
        self.assertEqual(msgs[0]["meta"]["levels"], [0, 0])
        rows = [m["row"] for m in msgs if "row" in m]
        self.assertEqual([r["sentence"] for r in rows],
                         ["결재 상신 시 모바일 알림을 발송하여야 함", "인사 발령 내역을 엑셀로 다운로드하여야 함"])
        self.assertEqual(rows[0]["example"]["org"], "OO공사")
        self.assertIn("done", msgs[-1])

    def test_errors(self):
        self.assertEqual(self.client.post(self.url, {"actions": " "}).status_code, 400)
        with mock.patch.object(llm, "available", return_value=False):
            self.assertEqual(self.client.post(self.url, {"actions": "결재 알림"}).status_code, 503)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        from django.contrib.auth.models import User
        from .models import Draft
        other = Draft.objects.create(title="남의 초안", owner=User.objects.create_user("x2", password="pw-test-only"))
        self.assertEqual(self.client.post(f"/drafts/{other.pk}/ai-polish/", {"actions": "x"}).status_code, 404)
