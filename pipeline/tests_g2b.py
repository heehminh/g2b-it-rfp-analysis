"""나라장터 자동 수집 (g2b_collect, g2b_docs) — API·다운로드는 가짜로 바꿔서 시험 (실제 호출 없음)"""
import tempfile
from datetime import date, timedelta
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings

from . import store
from .models import Notice, Requirement, Run, Source
from .sources import g2b
from .tests import HWPX_ROWS, make_hwpx

PERSONAL = {"ntceInsttOfclNm": "담당자", "ntceInsttOfclTelNo": "02-000-0000", "ntceInsttOfclEmailAdrs": "a@example.com",
            "dminsttOfclEmailAdrs": "b@example.com", "exctvNm": "집행관", "crdtrNm": "채권자"}


def bid(no, name, lrg="ICT 서비스", ord_="000", day="2025-01-07 10:00:00", **kw):
    it = {"bidNtceNo": no, "bidNtceOrd": ord_, "bidNtceNm": name, "ntceInsttNm": "OO시", "dminsttNm": "OO시",
          "bidNtceDt": day, "pubPrcrmntLrgClsfcNm": lrg, "presmptPrce": "100000000", **PERSONAL}
    it.update(kw)
    return it


def prespec(no, name, sw="N", day="2025-01-08 10:00:00", **kw):
    it = {"bfSpecRgstNo": no, "prdctClsfcNoNm": name, "orderInsttNm": "OO시", "rlDminsttNm": "OO시",
          "rcptDt": day, "swBizObjYn": sw, "ofclNm": "담당자", "ofclTelNo": "010-0000-0000"}
    it.update(kw)
    return it


class G2bRuleTests(TestCase):
    def test_sanitize_drops_personal_and_unknown_keys(self):
        clean = g2b.sanitize(bid("R25BK00000001", "정보시스템 유지관리", newFieldFromApi="x"), "bid")
        self.assertFalse(set(PERSONAL) & set(clean))
        self.assertNotIn("newFieldFromApi", clean)
        self.assertEqual(clean["bidNtceNm"], "정보시스템 유지관리")
        clean = g2b.sanitize(prespec("R25BD00000001", "업무포털 구축"), "prespec")
        self.assertNotIn("ofclNm", clean)
        self.assertNotIn("ofclTelNo", clean)

    def test_selection(self):
        self.assertTrue(g2b.is_ict_bid(bid("1", "운영 용역", lrg=" ICT 서비스 ")))  # 앞뒤 공백
        self.assertFalse(g2b.is_ict_bid(bid("2", "청사 청소 용역", lrg="시설물관리 및 청소서비스")))
        self.assertTrue(g2b.is_ict_bid(bid("3", "홈페이지 운영 용역", lrg="기타")))  # 분류가 달라도 키워드
        self.assertFalse(g2b.is_ict_bid(bid("4", "전산실 청소 용역", lrg="기타")))  # 제외 키워드
        self.assertTrue(g2b.is_ict_prespec(prespec("1", "용역", sw="Y")))
        self.assertTrue(g2b.is_ict_prespec(prespec("2", "용역", prdctDtlList="[1^8111180101^정보시스템유지관리서비스]")))
        self.assertFalse(g2b.is_ict_prespec(prespec("3", "도서 운반 용역")))

    def test_focus_and_rfp_file(self):
        self.assertTrue(g2b.is_focus("2027년 업무포털(EIP) 유지관리 및 기능개선사업"))
        self.assertTrue(g2b.is_focus("부천도시공사 업무통합관리시스템(ERP) 기능고도화"))
        self.assertFalse(g2b.is_focus("2027년 행정정보통신망 유지보수 용역"))
        self.assertFalse(g2b.is_focus("청사 CCTV 유지관리"))
        self.assertTrue(g2b.is_focus("새마을금고 정보계시스템 재구축 PMO 용역"))
        self.assertTrue(g2b.is_focus("그룹포털 고도화 용역"))
        self.assertTrue(g2b.is_focus("임직원 포털 구축"))
        self.assertTrue(g2b.is_focus("차세대 통합정보시스템 구축 ISP 수립"))
        self.assertFalse(g2b.is_focus("정보시스템 통합 유지보수 용역"))
        self.assertFalse(g2b.is_focus("종합정보시스템 고도화 및 유지관리"))
        self.assertFalse(g2b.is_focus("입시종합정보시스템 임차"))
        self.assertFalse(g2b.is_focus("광양시 버스정보시스템 재구축 용역"))
        self.assertFalse(g2b.is_focus("2025년 공간정보시스템 고도화 용역"))
        self.assertTrue(g2b.is_focus("부천도시공사 통합정보시스템 구축"))
        self.assertFalse(g2b.is_focus("통합정보시스템 구축 감리 용역"))
        self.assertTrue(g2b.is_rfp_file("8. 제안요청서(최종) - 재공고.hwp"))
        self.assertTrue(g2b.is_rfp_file("(과업지시서) 2027년 행정정보.hwpx"))
        self.assertFalse(g2b.is_rfp_file("7. 입찰공고문 - 재공고.hwp"))
        self.assertFalse(g2b.is_rfp_file("용역붙임자료(2026).zip"))
        self.assertFalse(g2b.is_rfp_file("청렴계약이행서약서.hwp"))


def run_collect(*args):
    out = StringIO()
    call_command("g2b_collect", "--sleep", "0", *args, stdout=out)
    return out.getvalue()


class CollectTests(TestCase):
    def test_collect_links_and_resumes(self):
        bids = [bid("R25BK00000001", "그룹웨어 유지관리", bfSpecRgstNo="R25BD00000001"),
                bid("R25BK00000002", "청사 청소 용역", lrg="시설물관리 및 청소서비스")]
        # 사전규격 1은 분류·키워드가 없지만 저장한 입찰공고가 가리키므로 함께 저장, 2는 관계없음
        pres = [prespec("R25BD00000001", "2025년 업무 개선 용역"), prespec("R25BD00000002", "도서 운반 용역")]
        with mock.patch.object(g2b, "list_bids", return_value=bids) as lb, \
                mock.patch.object(g2b, "list_prespecs", return_value=pres) as lp:
            run_collect("--begin", "20250106", "--end", "20250112")
            self.assertEqual(lb.call_count, 1)
            self.assertEqual(lp.call_count, 1)
            b = Notice.objects.get(source=Source.G2B_BID)
            p = Notice.objects.get(source=Source.G2B_PRESPEC)
            self.assertEqual(b.notice_no, "R25BK00000001")
            self.assertEqual(p.notice_no, "R25BD00000001")
            self.assertEqual(b.project_id, p.project_id)  # 사전규격번호로 같은 사업
            self.assertFalse(set(PERSONAL) & set(b.raw))
            self.assertNotIn("ofclNm", p.raw)
            runs = Run.objects.filter(kind="g2b_collect", status=Run.Status.OK)
            self.assertEqual(runs.count(), 2)
            self.assertEqual(runs.get(source=Source.G2B_BID).counts["전체"], 2)
            self.assertEqual(runs.get(source=Source.G2B_BID).counts["정보화"], 1)
            # 다시 실행: 오래전에 끝난 구간은 건너뜀
            run_collect("--begin", "20250106", "--end", "20250112")
            self.assertEqual(lb.call_count, 1)
            self.assertEqual(lp.call_count, 1)

    def test_api_error_stops_and_resumes(self):
        calls = []

        def first_run(s, e):
            calls.append(s)
            if len(calls) == 2:
                raise g2b.ApiError("22 LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS")
            return [bid(f"R25BK0000000{len(calls)}", "정보시스템 유지관리")]

        with mock.patch.object(g2b, "list_bids", side_effect=first_run), \
                mock.patch.object(g2b, "list_prespecs", return_value=[]) as lp:
            out = run_collect("--begin", "20250106", "--end", "20250119")
            self.assertIn("이어서", out)
            lp.assert_not_called()  # 멈춘 뒤 사전규격은 받지 않음
        self.assertEqual(Notice.objects.count(), 1)
        self.assertTrue(Run.objects.filter(status=Run.Status.FAIL, window_begin=date(2025, 1, 13)).exists())
        with mock.patch.object(g2b, "list_bids", return_value=[]) as lb, \
                mock.patch.object(g2b, "list_prespecs", return_value=[]):
            run_collect("--begin", "20250106", "--end", "20250119")
            self.assertEqual([c.args[0] for c in lb.call_args_list], [date(2025, 1, 13)])  # 실패한 구간부터

    def test_recent_window_always_refetched(self):
        day = (date.today() - timedelta(days=2)).strftime("%Y%m%d")
        with mock.patch.object(g2b, "list_bids", return_value=[]) as lb:
            run_collect("--kind", "bid", "--begin", day, "--end", day)
            run_collect("--kind", "bid", "--begin", day, "--end", day)
        self.assertEqual(lb.call_count, 2)

    def test_max_calls(self):
        def fake(s, e):
            g2b.calls_made += 6
            return []
        with mock.patch.object(g2b, "list_bids", side_effect=fake) as lb:
            run_collect("--kind", "bid", "--begin", "20250106", "--end", "20250202", "--max-calls", "10")
        self.assertEqual(lb.call_count, 2)  # 6 → 12 에서 멈춤


class DocsTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        ov = override_settings(RFP_DIR=Path(self.tmp.name))
        ov.enable()
        self.addCleanup(ov.disable)
        p = mock.patch("pipeline.management.commands.g2b_docs.DELAY", 0)
        p.start()
        self.addCleanup(p.stop)

    def notice(self, kind, it):
        source = Source.G2B_BID if kind == "bid" else Source.G2B_PRESPEC
        n, _ = store.upsert_notice(source, store.g2b_fields(source, it), g2b.sanitize(it, kind))
        store.assign_project(n)
        return n

    @staticmethod
    def fake_download(url, dest_dir, index, given_name="", headers=None):
        dest_dir.mkdir(parents=True, exist_ok=True)
        path = dest_dir / f"{index:02d}_{given_name}"
        path.write_bytes(make_hwpx(HWPX_ROWS))
        return path

    def test_bid_docs(self):
        files = dict(ntceSpecFileNm1="입찰공고문.hwp", ntceSpecDocUrl1="https://example.invalid/1",
                     ntceSpecFileNm2="제안요청서.hwpx", ntceSpecDocUrl2="https://example.invalid/2")
        old = self.notice("bid", bid("R25BK00000010", "OO 그룹웨어 고도화", ord_="000", **files))
        new = self.notice("bid", bid("R25BK00000010", "OO 그룹웨어 고도화", ord_="001", **files))
        cancel = self.notice("bid", bid("R25BK00000011", "OO ERP 유지관리", ntceKindNm="취소공고", **files))
        other = self.notice("bid", bid("R25BK00000012", "청사 CCTV 유지관리", **files))
        with mock.patch("pipeline.management.commands.g2b_docs.download", side_effect=self.fake_download) as dl:
            call_command("g2b_docs", "--limit", "10", stdout=StringIO())
        self.assertEqual([c.args[3] for c in dl.call_args_list], ["제안요청서.hwpx"])  # 공고문은 받지 않음
        new.refresh_from_db()
        self.assertEqual(new.documents.count(), 1)
        self.assertGreater(Requirement.objects.filter(document__notice=new).count(), 0)
        for n in (new, old, cancel):
            n.refresh_from_db()
            self.assertIsNotNone(n.docs_checked)
        other.refresh_from_db()
        self.assertIsNone(other.docs_checked)  # 중점 분야가 아니면 받지 않음
        self.assertEqual(old.documents.count(), 0)

    def test_prespec_header_name_and_project_skip(self):
        it = prespec("R25BD00000020", "OO 업무포털 구축", sw="Y",
                     specDocFileUrl1="https://example.invalid/a", specDocFileUrl2="https://example.invalid/b")
        pre = self.notice("prespec", it)
        names = {"https://example.invalid/a": "공고문.hwp", "https://example.invalid/b": "과업지시서.hwpx"}

        def fake_if(url, dest_dir, index, accept, given_name=""):
            name = names[url]
            if not accept(name):
                return None, name
            return self.fake_download(url, dest_dir, index, name), name

        with mock.patch("pipeline.management.commands.g2b_docs.download_if", side_effect=fake_if):
            call_command("g2b_docs", stdout=StringIO())
        self.assertEqual(list(pre.documents.values_list("file_name", flat=True)), ["02_과업지시서.hwpx"])
        self.assertGreater(Requirement.objects.filter(project_id=pre.project_id).count(), 0)
        # 같은 사업의 입찰공고: 요구사항이 이미 있으므로 받지 않음
        b = self.notice("bid", bid("R25BK00000020", "OO 업무포털 구축", bfSpecRgstNo="R25BD00000020",
                                   ntceSpecFileNm1="제안요청서.hwp", ntceSpecDocUrl1="https://example.invalid/c"))
        self.assertEqual(b.project_id, pre.project_id)
        # 다른 사업 공고 하나 더: --limit 1 이어도 요구사항 있는 사업(b)이 자리를 차지하지 않고 이것을 받음
        c = self.notice("bid", bid("R25BK00000021", "OO 그룹웨어 유지관리",  # 점수가 b 보다 낮아 예전에는 b 뒤로 밀림
                                   ntceSpecFileNm1="제안요청서.hwp", ntceSpecDocUrl1="https://example.invalid/d"))
        with mock.patch("pipeline.management.commands.g2b_docs.download", side_effect=self.fake_download) as dl:
            call_command("g2b_docs", "--limit", "1", stdout=StringIO())
        self.assertEqual([c_.args[0] for c_ in dl.call_args_list], ["https://example.invalid/d"])
        b.refresh_from_db()
        self.assertIsNotNone(b.docs_checked)
        c.refresh_from_db()
        self.assertIsNotNone(c.docs_checked)

    def test_lock_skips_when_other_run_holds_it(self):
        import tempfile
        from pathlib import Path
        from pipeline.management.commands.collect_daily import Lock
        tmp = tempfile.TemporaryDirectory()   # 실제 한꺼번에 받기가 쥔 잠금과 부딪히지 않게 임시 폴더
        self.addCleanup(tmp.cleanup)
        p = mock.patch("pipeline.management.commands.collect_daily.log_dir", return_value=Path(tmp.name))
        p.start()
        self.addCleanup(p.stop)
        n = self.notice("bid", bid("R25BK00000050", "OO 그룹웨어 구축",
                                   ntceSpecFileNm1="제안요청서.hwp", ntceSpecDocUrl1="https://example.invalid/e"))
        held = Lock(Path(tmp.name) / "g2b_docs.lock")
        self.assertTrue(held.acquire())
        try:
            out = StringIO()
            with mock.patch("pipeline.management.commands.g2b_docs.download") as dl:
                call_command("g2b_docs", "--lock", stdout=out)
            dl.assert_not_called()
            self.assertIn("실행 중", out.getvalue())
        finally:
            held.release()
        # --lock-wait: 다른 받기가 끝나기를 기다렸다가 받음 (기다리는 동안 잠금이 풀림)
        self.assertTrue(held.acquire())
        with mock.patch("pipeline.management.commands.g2b_docs.time.sleep", side_effect=lambda s: held.release()), \
                mock.patch("pipeline.management.commands.g2b_docs.download", side_effect=self.fake_download) as dl:
            call_command("g2b_docs", "--lock", "--lock-wait", "5", stdout=StringIO())
        self.assertEqual(dl.call_count, 1)
        n.refresh_from_db()
        self.assertIsNotNone(n.docs_checked)

    def test_notice_option_ignores_focus_and_checked(self):
        files = dict(ntceSpecFileNm1="입찰공고문.hwp", ntceSpecDocUrl1="https://example.invalid/1",
                     ntceSpecFileNm2="제안요청서.hwpx", ntceSpecDocUrl2="https://example.invalid/2")
        n = self.notice("bid", bid("R25BK00000040", "OO 여신시스템 재구축 PMO 용역", **files))
        other = self.notice("bid", bid("R25BK00000041", "OO 여신시스템 재구축 감리 용역", **files))
        with mock.patch("pipeline.management.commands.g2b_docs.download", side_effect=self.fake_download) as dl:
            call_command("g2b_docs", stdout=StringIO())  # 기본: 중점 분야가 아니라 받지 않음
            dl.assert_not_called()
            err = StringIO()
            call_command("g2b_docs", "--notice", "R25BK00000040", "R25BK99999999", stdout=StringIO(), stderr=err)
        self.assertEqual([c.args[3] for c in dl.call_args_list], ["제안요청서.hwpx"])
        self.assertIn("R25BK99999999", err.getvalue())  # DB에 없는 번호는 알려 줌
        n.refresh_from_db()
        other.refresh_from_db()
        self.assertGreater(Requirement.objects.filter(document__notice=n).count(), 0)
        self.assertIsNone(other.docs_checked)  # 지정하지 않은 공고는 그대로

    def test_permanent_errors_leave_queue_transient_retry(self):
        import urllib.error
        errors = {
            "R25BK00000031": urllib.error.HTTPError("u", 404, "Not Found", {}, None),  # 없는 파일 → 다시 안 받음
            "R25BK00000032": ValueError("깨진 문서"),                                  # 다시 해도 같음
            "R25BK00000033": urllib.error.HTTPError("u", 503, "Unavailable", {}, None),  # 서버 일시 오류 → 다시
            "R25BK00000034": urllib.error.URLError("timed out"),                      # 네트워크 → 다시
        }
        ns = {no: self.notice("bid", bid(no, f"OO ERP 구축 {no[-2:]}", ntceSpecFileNm1="제안요청서.hwp",
                                         ntceSpecDocUrl1=f"https://example.invalid/{no}"))
              for no in errors}

        def fail(url, *a, **kw):
            raise errors[url.rsplit("/", 1)[1]]

        out = StringIO()
        with mock.patch("pipeline.management.commands.g2b_docs.download", side_effect=fail):
            call_command("g2b_docs", stdout=out)
        checked = {no for no, n in ns.items() if Notice.objects.get(pk=n.pk).docs_checked}
        self.assertEqual(checked, {"R25BK00000031", "R25BK00000032"})
        self.assertIn("(다음에 다시 시도)", out.getvalue())
        self.assertIn("(다시 받지 않음)", out.getvalue())
        self.assertEqual(Run.objects.get(kind="g2b_docs").status, Run.Status.FAIL)


class SafeNameTests(TestCase):
    def test_tab_and_trailing_dot(self):
        from pipeline.sources.http import safe_name
        self.assertEqual(safe_name("스마트시티 도보네트워크 \tDB 구축"), "스마트시티 도보네트워크 _DB 구축")
        self.assertEqual(safe_name("a:b?.. "), "a_b_")
        self.assertEqual(safe_name(" . "), "file")
