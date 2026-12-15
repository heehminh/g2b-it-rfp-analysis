"""초안 만들기 마법사: 비교 범위(분야+사업유형 → 분야 → 전체), 후보·체크, 단계 이동, 초안 만들기, Word 내려받기"""
import io
import re

from docx.oxml.ns import qn

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from . import drafting, gaps, infopick, reqparams, rfpdoc, skeleton, style, wizard
from .models import Document, Draft, DraftMember, DraftRole, Notice, Project, Requirement, Source
from .tests import StaffMixin

DETAIL = "○ 사용자별 권한을 부여하여야 함\n○ 권한 변경 이력을 남겨야 함"


class DetailBlocksTests(SimpleTestCase):
    def test_inline_bullets_split(self):
        got = drafting.detail_blocks("ㅇ 성능 개발 방안 제시 ㅇ 성능테스트 실시 ○ 결과 보고", style.DEFAULT)
        self.assertEqual(got, ["○ 성능 개발 방안 제시", "○ 성능테스트 실시", "○ 결과 보고"])


class InfoPickParseTests(SimpleTestCase):
    """기본정보 짧은 칸 후보: 본문에서 사업기간 뽑기, 계약방식 맞추기, 금액 한글 표기"""

    def test_period(self):
        self.assertEqual(infopick.period_of("1. 사업명 : OO\n2. 사업기간 : 계약일로부터 약 5개월\n"), "계약일로부터 5개월")
        self.assertEqual(infopick.period_of("사업기간: 계약 체결일로부터 8개월(2026년 1월1일부터)"), "계약일로부터 8개월")
        self.assertEqual(infopick.period_of("사업기간 : 착수일로부터 10개월"), "착수일로부터 10개월")
        self.assertEqual(infopick.period_of("사업 기간 : 계약일로부터 180일"), "계약일로부터 180일")
        self.assertEqual(infopick.period_of("사업기간 산정 46\n계약일로부터 6개월"), "")   # 다음 줄은 안 봄 (목차 등)
        self.assertEqual(infopick.period_of("사업기간 : 2026. 1. 1. ~ 12. 31."), "")

    def test_contract(self):
        self.assertEqual(infopick.contract_of("제한경쟁", "낙찰자 결정방법: 협상에 의한 계약"), "제한경쟁입찰, 협상에 의한 계약")
        self.assertEqual(infopick.contract_of("일반경쟁", "적격심사 기준"), "일반경쟁입찰, 적격심사")
        self.assertEqual(infopick.contract_of("수의계약", "협상에 의한 계약"), "수의계약")
        self.assertEqual(infopick.contract_of("", "협상에 의한 계약"), "협상에 의한 계약")
        self.assertEqual(infopick.contract_of("", "본문"), "")

    def test_budget_text(self):
        self.assertEqual(infopick.budget_text(1_000_000_000), "금 일십억원정(₩1,000,000,000)")
        self.assertEqual(infopick.hangul_won(1_250_000_000), "일십이억오천만")
        self.assertEqual(infopick.hangul_won(10_500_000), "일천오십만")
        self.assertEqual(infopick._quartiles([100_000_000, 200_000_000, 300_000_000, 400_000_000, 500_000_000]),
                         [200_000_000, 300_000_000, 400_000_000])


class ReqParamsTests(SimpleTestCase):
    """성능·보안 고르기 칸: 세부내용에서 값 뽑기, 골격 문구에 넣기, 다른 값 알림"""

    def test_values_in(self):
        resp, keep, fail, conc = (reqparams.BY_KEY[k] for k in ("resp", "keep", "fail", "conc"))
        self.assertEqual(reqparams.values_in("○ 화면 응답시간 3초 이내\n○ 대량 조회 응답 10초 이내", resp), {"3초 이내"})
        self.assertEqual(reqparams.values_in("접속기록은 12개월 이상 보관", keep), {"1년"})
        self.assertEqual(reqparams.values_in("접속 기록을 6개월 이상 보관", keep), set())   # 법정 기준보다 짧음
        self.assertEqual(reqparams.values_in("비밀번호 5회 이상 연속 실패 시 잠금", fail), {"5회"})
        self.assertEqual(reqparams.values_in("로그인 실패가 3회 넘으면", fail), {"3회"})
        self.assertEqual(reqparams.values_in("동시 접속자 1,500명 기준", conc), {"1,500명"})

    def test_apply(self):
        t = skeleton.TOPICS["access"]
        self.assertEqual(skeleton.detail(t), skeleton.detail(t, None, {}))   # 정하지 않으면 예전 문구
        self.assertIn("[발주기관 확정 필요: 보관 기간]", skeleton.detail(t))
        got = skeleton.detail(t, None, {"keep": "2년", "fail": "5회", "mfa": "모든 사용자"})
        self.assertIn("2년 이상 보관", got)
        self.assertIn("로그인 5회 연속 실패 시 계정 잠금", got)
        self.assertIn("모든 사용자에게 2단계 인증", got)
        self.assertNotIn("발주기관 확정 필요", got)
        self.assertNotIn("2단계 인증", skeleton.detail(t, None, {"mfa": "적용 안 함"}))
        self.assertIn("1초 이내에 응답", skeleton.detail(skeleton.TOPICS["response"], None, {"resp": "1초 이내"}))

    def test_link_and_migration(self):
        v = reqparams.picked({"param_link_to": ["전자결재", "그룹웨어"], "param_link_to_text": "철도운영정보, 전자결재",
                              "param_link_how": ["API(REST 등)"], "param_mig_range": "최근 5년 데이터",
                              "param_mig_trial": reqparams.CUSTOM, "param_mig_trial_text": "4회 이상"})
        self.assertEqual(v["link_to"], "전자결재, 그룹웨어, 철도운영정보")   # 체크 + 그 밖에, 겹치면 한 번
        got = skeleton.detail(skeleton.TOPICS["interface"], None, v)
        self.assertIn("  - 연계 방식: API(REST 등)", got)
        self.assertIn("연계 대상: 전자결재, 그룹웨어, 철도운영정보", got)
        self.assertNotIn("발주기관 확정 필요", got)
        got = skeleton.detail(skeleton.TOPICS["migration"], None, v)
        self.assertIn("이관 대상: [발주기관 확정 필요: 이관 대상 시스템], 최근 5년 데이터", got)   # 안 정한 쪽은 자리표시
        self.assertIn("모의 이관을 4회 이상", got)
        self.assertEqual(reqparams.picked({"param_link_to": [], "param_link_to_text": " , "}), {})

    def test_test_and_support(self):
        war, hour = reqparams.BY_KEY["warranty"], reqparams.BY_KEY["fix_time"]
        self.assertEqual(reqparams.values_in("하자보수 기간은 검수 후 12개월", war), {"1년"})
        self.assertEqual(reqparams.values_in("하자보수 기간 3개월", war), set())
        self.assertEqual(reqparams.values_in("장애 접수 후 4시간 이내 도착\n교육은 2시간 이내", hour), {"4시간 이내"})
        v = reqparams.picked({"param_test_kinds": ["인수", "단위"], "param_test_kinds_text": "회귀 테스트",
                              "param_defect": reqparams.DEFECT_RULES[1], "param_edu_who": ["업무 사용자", "시스템 관리자"],
                              "param_edu_count": "2회 이상", "param_warranty": "2년", "param_fix_time": "4시간 이내"})
        got = skeleton.detail(skeleton.TOPICS["test"], None, v)
        self.assertIn("○ 단위·인수·회귀 테스트 계획을", got)   # 정해 둔 순서, 직접 적은 것은 뒤
        self.assertIn("○ 치명·중대 결함을 모두 조치한 뒤 개통하여야 함", got)
        got = skeleton.detail(skeleton.TOPICS["education"], None, v)
        self.assertIn("업무 사용자·시스템 관리자 교육 계획을 수립하여 발주기관 승인을 받고 대상별 2회 이상 교육을 실시하여야 함", got)
        got = skeleton.detail(skeleton.TOPICS["warranty"], None, v)
        self.assertIn("검수 완료일로부터 2년 동안", got)
        self.assertIn("장애 접수 후 4시간 이내에 조치", got)
        self.assertNotIn("발주기관 확정 필요", got)
        self.assertEqual(reqparams.topics_of(v), {"test", "education", "warranty"})
        from .models import DraftItem   # 도착·복구 시간은 한 줄에 다른 뜻으로 같이 나와 다른 값 알림 안 함
        it = DraftItem(category="PSR", name="하자보수", detail="○ 하자보수 기간 1년\n○ 장애 시 2시간 이내 도착, 24시간 이내 복구")
        self.assertEqual(len(drafting.param_warnings(it, v)), 1)   # 하자보수 기간만

    def test_quality(self):
        t = skeleton.TOPICS["accessibility"]
        v = reqparams.picked({"param_a11y": "웹 접근성 품질인증 취득", "param_browsers": ["Chrome", "Edge"],
                              "param_browsers_text": "Whale", "param_mobile": "반응형 화면 (PC·모바일 같이)"})
        got = skeleton.detail(t, None, v)
        self.assertIn("○ 「한국형 웹 콘텐츠 접근성 지침」을 준수하고 웹 접근성 품질인증을 받아야 함", got)
        self.assertIn("○ 웹 브라우저(Chrome, Edge, Whale)에서 같은 기능과 화면을", got)
        self.assertIn("○ PC와 모바일 기기에서 같은 업무를 볼 수 있도록 반응형 화면을", got)
        got = skeleton.detail(t, None, {"mobile": "PC 화면만"})
        self.assertEqual(got, skeleton.detail(t))   # 모바일 문장을 넣지 않음 → 기본 문구 그대로
        self.assertIn("모바일 화면: 결재만 모바일", skeleton.detail(t, None, {"mobile": "결재만 모바일"}))
        self.assertEqual(reqparams.topics_of(v), {"accessibility"})

    def test_param_warnings(self):
        from .models import DraftItem
        it = DraftItem(category="PER", name="성능", detail="○ 조회 화면 응답 3초 이내")
        self.assertEqual(len(drafting.param_warnings(it, {"resp": "2초 이내"})), 1)
        self.assertEqual(drafting.param_warnings(it, {"resp": "3초 이내"}), [])
        self.assertEqual(drafting.param_warnings(it, {"keep": "2년"}), [])   # 다른 분류 칸은 안 봄


TYPE = dict(seen1="1", system="ERP", biz_type="고도화", seen2="1", source="standard", seen3="1")


@override_settings(STYLE_REF="", OUR_ORG="")
class WizardTests(StaffMixin, TestCase):
    def mk(self, name, fields, biz, reqs):
        p = Project.objects.create(key=name, name=name, demand_org="OO", fields=fields, field=fields[0], biz_type=biz)
        n = Notice.objects.create(source=Source.MANUAL, notice_no=name, title=name, project=p)
        d = Document.objects.create(notice=n, file_name="r.hwp", kind=Document.Kind.RFP)
        for i, (cat, rid, rn) in enumerate(reqs):
            Requirement.objects.create(document=d, project=p, seq=i, req_id=rid, category=cat, name=rn,
                                       detail=f"{DETAIL}\n○ {rn} 제공하여야 함")
        return p

    def setUp(self):
        from unittest import mock
        cache.clear()
        super().setUp()
        self.enterContext(mock.patch.object(wizard, "MIN_BIZ_POOL", 3))   # 테스트 사업이 몇 개뿐이라 낮춤
        sfr, ser = "기능 요구사항", "보안 요구사항"
        common = [(sfr, "SFR-001", "권한 관리"), (sfr, "SFR-002", "통합 검색"), (ser, "SER-001", "개인정보 보호")]
        for i in range(3):
            self.mk(f"ERP 고도화 {i}", ["ERP"], "고도화", common)
        self.mk("ERP 신규 0", ["ERP"], "신규 구축", [(sfr, "SFR-001", "예산 편성"), (sfr, "SFR-002", "권한 관리")])
        self.mk("ERP 신규 1", ["ERP"], "신규 구축", [(sfr, "SFR-001", "예산 편성")])

    def test_pool_scope(self):
        self.assertEqual(gaps.pool(["ERP"], "고도화")[1], "field_biz")
        self.assertEqual(len(gaps.pool(["ERP"], "고도화")[0]), 3)
        self.assertEqual(gaps.pool(["ERP"], "신규 구축")[1], "field")   # 2개뿐 → 분야만
        self.assertEqual(gaps.pool(["ERP"], "고도화", min_biz=4)[1], "field")
        self.assertEqual(gaps.pool(["업무포털"], "고도화")[1], "all")

    def test_candidates_only_chosen_categories(self):
        res = wizard.candidates("ERP", "고도화", [], [])
        cats = [c for c, _, _ in res["groups"]]
        self.assertEqual(cats, ["SFR"])
        names = [r["name"] for r in res["groups"][0][2]]
        self.assertIn("권한 관리", names)
        self.assertTrue(all(r["checked"] for r in res["groups"][0][2]))
        res = wizard.candidates("ERP", "고도화", ["SER"], ["통합 검색", "전자결재 연계"])
        self.assertEqual([c for c, _, _ in res["groups"]], ["SFR", "SER"])
        self.assertEqual(res["groups"][0][2][0]["name"], "통합 검색")   # 꼭 넣을 기능이 맨 위
        self.assertEqual(res["missing"], ["전자결재 연계"])

    def test_chosen_category_gets_min_picks(self):
        """고른 분류에 점수 기준을 넘는 후보가 없어도 0건이 되지 않게 많이 나오는 것부터 MIN_PICK 개 체크"""
        self.mk("ERP 고도화 S", ["ERP"], "고도화", [("성능 요구사항", "PER-001", "응답 시간")])
        self.mk("ERP 고도화 T", ["ERP"], "고도화", [("성능 요구사항", "PER-001", "응답 시간")])
        from unittest import mock
        with mock.patch.object(wizard, "PRESELECT_SCORE", 2.0):   # 아무것도 기준을 못 넘게
            res = wizard.candidates("ERP", "고도화", ["SER", "PER"], [])
        groups = {c: rows for c, _, rows in res["groups"]}
        self.assertFalse(any(r["checked"] for r in groups["SFR"]))   # 기능은 보장하지 않음
        for c in ("SER", "PER"):
            self.assertTrue(groups[c] and all(r["checked"] and r["min_pick"] for r in groups[c][:wizard.MIN_PICK]), c)
        res = wizard.candidates("ERP", "고도화", ["SER"], [])   # 기준을 넘는 것이 있으면 표시 없음
        self.assertFalse(any(r.get("min_pick") for _, _, rows in res["groups"] for r in rows))

    def test_vague_names_dropped_and_small_biz_pool_widens(self):
        self.mk("ERP 고도화 X", ["ERP"], "고도화", [("기능 요구사항", "SFR-009", "일반사항")])
        self.mk("ERP 고도화 Y", ["ERP"], "고도화", [("기능 요구사항", "SFR-009", "일반사항")])
        names = [r["name"] for r in wizard.candidates("ERP", "고도화", [], [])["groups"][0][2]]
        self.assertNotIn("일반사항", names)
        wizard.MIN_BIZ_POOL = 99   # setUp 의 mock.patch 가 끝나면 되돌림
        self.assertEqual(wizard.candidates("ERP", "고도화", [], [])["scope"], "field")

    def post(self, **data):
        return self.client.post("/drafts/wizard/", data)

    def test_params_fill_skeleton(self):
        """성능·보안 칸에서 정한 값: 골격 문구에 넣어 꼭 넣고, 같은 주제의 후보는 빼고, meta 에 남겨 빠진 요구사항 화면에서도 씀"""
        for n in "ST":
            self.mk(f"ERP 고도화 {n}", ["ERP"], "고도화", [("성능 요구사항", "PER-001", "응답 시간")])
        base = dict(TYPE, title="우리 ERP 고도화", style_ref="")
        r = self.post(**base, go="4")
        self.assertContains(r, "성능 조건 (PER)")
        self.assertContains(r, "보안 조건 (SER)")
        self.assertContains(r, 'name="param_resp" value="3초 이내"')   # 흔한 기준 (데이터가 없어도)
        self.assertContains(r, 'name="param_resp" value="" checked')   # 처음엔 정하지 않음
        # 대신 뺄 후보는 주제마다: 응답시간 칸 안내에만 나오고 동시 사용자 칸 안내에는 없음
        topics = dict(re.findall(r'<li data-topic="([^"]+)">(.*?)</li>', r.content.decode(), re.S))
        self.assertIn('<span class="tag">응답 시간</span>', topics["응답시간"])
        self.assertNotIn("응답 시간", topics["동시 사용자 및 처리량"])
        self.assertIn("중 하나라도", topics["접근통제 및 인증"])   # 칸이 여럿인 주제
        picks = [row["key"] for _, _, rows in r.context["res"]["groups"] for row in rows if row["on"]]
        r = self.post(**base, seen4="1", cats=r.context["cats"], sig=r.context["sig"], pick=picks, go="create",
                      param_resp="2초 이내", param_keep=reqparams.CUSTOM, param_keep_text="3년", param_fail="")
        d = Draft.objects.get()
        self.assertEqual(d.meta["params"], {"resp": "2초 이내", "keep": "3년"})
        names = [i.name for i in d.items.all()]
        self.assertNotIn("응답 시간", names)   # 같은 주제 후보는 대신 뺌
        resp = d.items.get(name="응답시간")
        self.assertIn("2초 이내에 응답", resp.detail)
        self.assertIn("3년 이상 보관", d.items.get(name="접근통제 및 인증").detail)
        # 빠진 요구사항 화면에서 골격을 추가해도 정한 값
        d.items.filter(name="응답시간").delete()
        self.client.post(f"/drafts/{d.pk}/gaps/", {"skel": "response"})
        self.assertIn("2초 이내에 응답", d.items.get(name="응답시간").detail)

    def edit_data(self, d, **params):
        """초안 정보 수정 폼에 보낼 값 (기본정보는 그대로)"""
        data = {"title": d.title, "system": d.system, "biz_type": d.biz_type, "style_ref": d.style_ref, "memo": d.memo}
        data.update(params)
        return data

    def test_edit_params(self):
        """초안 정보 수정에서 고른 값 고치기: 저장된 값이 칸에 보이고, 바꾸면 예전 값 문구 그대로인 골격 요구사항만 다시 씀"""
        for p in Project.objects.filter(biz_type="고도화"):   # 연계 대상 후보 '전자결재'
            Requirement.objects.create(document=Document.objects.filter(notice__project=p).first(), project=p, seq=99,
                                       req_id="SFR-099", category="기능 요구사항", name="결재 연계",
                                       detail="○ 전자결재와 연계하여야 함")
        d = wizard.create_draft(self.user, {"title": "우리 ERP", "system": "ERP", "biz_type": "고도화", "style_ref": ""},
                                [], [], params={"resp": "2초 이내", "keep": "3년", "link_to": "전자결재, 회계 시스템"})
        r = self.client.get(f"/drafts/{d.pk}/edit/")
        self.assertContains(r, "요구사항 조건")
        self.assertContains(r, 'name="param_resp" value="2초 이내" checked')
        self.assertContains(r, 'name="param_keep" value="__custom__" checked')   # 목록에 없는 값 → 직접입력
        self.assertContains(r, 'value="3년"')
        self.assertContains(r, 'name="param_link_to" value="전자결재" checked')   # 여럿 고르는 칸: 후보에 있는 것은 체크
        self.assertContains(r, 'value="회계 시스템"')                              # 없는 것은 '그 밖에'
        self.assertNotContains(r, 'type="hidden" name="param_resp"')
        resp, acc = d.items.get(name="응답시간"), d.items.get(name="접근통제 및 인증")
        acc.detail += "\n○ 우리가 덧붙인 줄"
        acc.save()
        resp.confirmed = True
        resp.save()
        r = self.client.post(f"/drafts/{d.pk}/edit/", self.edit_data(
            d, param_resp="1초 이내", param_keep=reqparams.CUSTOM, param_keep_text="5년",
            param_link_to=["전자결재"], param_link_to_text="회계 시스템", param_mig_trial="2회 이상"), follow=True)
        d.refresh_from_db()
        self.assertEqual(d.meta["params"], {"resp": "1초 이내", "keep": "5년", "link_to": "전자결재, 회계 시스템",
                                            "mig_trial": "2회 이상"})
        resp.refresh_from_db()
        self.assertIn("1초 이내에 응답", resp.detail)
        self.assertFalse(resp.confirmed)   # 다시 썼으니 확인 전으로
        acc.refresh_from_db()
        self.assertIn("3년 이상 보관", acc.detail)   # 직접 고친 글은 그대로
        page = r.content.decode()
        self.assertIn("다시 쓴 요구사항", page)
        self.assertIn("직접 고친 글이라 그대로 둔 요구사항", page)
        self.assertIn("이 초안에 없는 요구사항", page)   # 데이터 이관 골격이 없음
        # 값을 모두 지우면 params 도 지움, 다시 쓴 응답시간은 기본 문구로
        self.client.post(f"/drafts/{d.pk}/edit/", self.edit_data(d))
        d.refresh_from_db()
        self.assertNotIn("params", d.meta)
        self.assertIn("3초 이내에 응답", d.items.get(name="응답시간").detail)

    def test_edit_params_rewrites_legacy_skeleton(self):
        """문구 검토(2026-12-15) 전에 만든 골격 요구사항도 고치지 않은 기본 문구로 알아보고 새 값·새 문구로 다시 씀"""
        from .models import Assist, DraftItem
        d = Draft.objects.create(title="옛 초안", owner=self.user, system="ERP", biz_type="고도화")
        prof = style.get(d.style_ref)
        old_text = "\n".join(f"{prof.bullet} {t}" for _, t in skeleton.LEGACY_LINES["access"])
        it = DraftItem.objects.create(draft=d, category="SER", seq=1, name="접근통제 및 인증", detail=old_text,
                                      assist=Assist.SKELETON)
        edited = DraftItem.objects.create(draft=d, category="PER", seq=1, name="동시 사용자 및 처리량", assist=Assist.SKELETON,
                                          detail=old_text.replace("관리하여야", "관리해야"))   # 사람이 고친 글
        self.client.post(f"/drafts/{d.pk}/edit/", self.edit_data(d, param_keep="1년", param_conc=reqparams.CUSTOM,
                                                                param_conc_text="500명"))
        it.refresh_from_db()
        self.assertIn("1년 이상 보관", it.detail)
        self.assertIn("처리한 정보주체 정보", it.detail)   # 새 문구로
        edited.refresh_from_db()
        self.assertIn("관리해야", edited.detail)   # 고친 글은 그대로

    def test_link_params_from_pool(self):
        """연계 대상 후보는 비교 사업의 연계 줄에서 (분류 가리지 않음), 체크한 것이 초안 연계 골격에 들어감"""
        for p in Project.objects.filter(biz_type="고도화"):
            Requirement.objects.create(document=Document.objects.filter(notice__project=p).first(), project=p, seq=99,
                                       req_id="SFR-099", category="기능 요구사항", name="결재 연계",
                                       detail="○ 그룹웨어 전자결재와 연계하여야 함")
        base = dict(TYPE, title="우리 ERP 고도화", style_ref="")
        r = self.post(**base, go="4")
        self.assertContains(r, "연계 조건 (SIR)")
        self.assertContains(r, "데이터 이관 조건 (DAR)")
        self.assertContains(r, 'name="param_link_to" value="전자결재"')
        self.assertContains(r, "현행 ERP 시스템")   # 대상 시스템 이름으로
        picks = [row["key"] for _, _, rows in r.context["res"]["groups"] for row in rows if row["on"]]
        self.post(**base, seen4="1", cats=r.context["cats"], sig=r.context["sig"], pick=picks, go="create",
                  param_link_to=["전자결재", "그룹웨어"], param_link_to_text="회계 시스템", param_mig_from="현행 ERP 시스템")
        d = Draft.objects.get()
        self.assertEqual(d.meta["params"]["link_to"], "전자결재, 그룹웨어, 회계 시스템")
        self.assertIn("연계 대상: 전자결재, 그룹웨어, 회계 시스템", d.items.get(name="시스템 연계").detail)
        self.assertIn("이관 대상: 현행 ERP 시스템,", d.items.get(name="데이터 이관").detail)

    def info_projects(self):
        """비교 사업 3곳의 제안요청서 본문·공고에 사업기간·계약방법·금액을 넣음"""
        for i, p in enumerate(Project.objects.filter(biz_type="고도화").order_by("pk")):
            p.amount = (i + 1) * 100_000_000
            p.save()
            Notice.objects.filter(project=p).update(contract_method="제한경쟁")
            Document.objects.filter(notice__project=p).update(
                text=f"사업기간 : 계약일로부터 {6 if i < 2 else 9}개월\n낙찰자 결정: 협상에 의한 계약")

    def test_info_choices_shown(self):
        self.info_projects()
        r = self.post(seen1="1", system="ERP", biz_type="고도화", seen2="1", source="standard", go="3")
        self.assertContains(r, "1. 계약일로부터 6개월")
        self.assertNotContains(r, "계약일로부터 9개월")   # 한 곳뿐
        self.assertContains(r, "1. 제한경쟁입찰, 협상에 의한 계약")
        self.assertContains(r, "금 이억원정(₩200,000,000)")
        self.assertContains(r, 'name="period_pick" value="__custom__" checked')   # 처음엔 직접입력
        self.assertContains(r, "2. 직접입력")   # 후보 1개 + 직접입력
        self.assertNotContains(r, 'type="hidden" name="period_pick"')   # 라디오와 같은 이름의 숨은 칸이 겹치지 않게

    def test_info_pick_saved(self):
        """후보를 고르면 (스크립트가 꺼져 칸이 비어도) 그 값, 직접입력이면 칸에 적은 값"""
        self.info_projects()
        base = dict(TYPE, title="우리 ERP 고도화", style_ref="", period="", period_pick="계약일로부터 6개월",
                    contract_method="협상에 의한 계약", contract_method_pick=infopick.CUSTOM)
        r = self.post(**base, go="3")
        self.assertContains(r, 'value="계약일로부터 6개월" checked')   # 3단계로 돌아와도 고른 것 유지
        self.create(base)
        d = Draft.objects.get()
        self.assertEqual((d.meta["period"], d.meta["contract_method"]), ("계약일로부터 6개월", "협상에 의한 계약"))
        self.assertNotIn("period_pick", d.meta)

    def create(self, base: dict):
        """4단계를 열어 처음 체크 상태 그대로 초안 만들기"""
        r = self.post(**base, go="4")
        picks = [row["key"] for _, _, rows in r.context["res"]["groups"] for row in rows if row["on"]]
        return self.post(**base, seen4="1", cats=r.context["cats"], sig=r.context["sig"], pick=picks, go="create")

    def test_steps_and_create(self):
        self.assertContains(self.client.get("/drafts/wizard/"), "1. 사업유형 선택")
        # 1단계를 비우고 다음 → 1단계에 머묾
        self.assertContains(self.post(seen1="1", go="2"), "1. 사업유형 선택")
        self.assertContains(self.post(seen1="1", system="ERP", biz_type="고도화", go="2"), "2. 양식 선택")
        r = self.post(seen1="1", system="ERP", biz_type="고도화", seen2="1", source="standard", go="3")
        self.assertContains(r, "3. 기본정보 입력")
        self.assertContains(r, "표준 양식")
        self.assertNotContains(r, "필수 항목입니다")   # 처음 보는 단계에서는 오류를 띄우지 않음
        base = dict(TYPE, title="우리 ERP 고도화", org="우리공사", period="8개월", style_ref="", goal="모바일 결재\n업무 통합")
        r = self.post(**base, go="4")
        self.assertContains(r, "4. 기준설정")
        self.assertContains(r, "고도화 사업 <b>3개</b>")
        sig = r.context["sig"]
        picks = [row["key"] for _, _, rows in r.context["res"]["groups"] for row in rows if row["on"]]
        skel = [s["topic"] for s in r.context["skel_rows"] if s["on"]]   # 후보에 없는 필수 골격 (처음엔 모두 체크)
        self.assertTrue(skel)
        self.assertContains(r, "고도화 필수 골격")
        self.assertEqual(Draft.objects.count(), 0)   # 만들기 전에는 저장하지 않음
        cats = r.context["cats"]
        keywords = r.context["keywords"]
        self.assertEqual(keywords, ["모바일 결재"])   # 목표에서 미리 넣음 (후보에 없어 새 기능으로)
        r = self.post(**base, seen4="1", cats=cats, sig=sig, pick=picks, keywords=", ".join(keywords), go="create")
        d = Draft.objects.get()
        self.assertRedirects(r, f"/drafts/{d.pk}/")
        self.assertEqual((d.biz_type, d.meta["org"], d.meta["period"]), ("고도화", "우리공사", "8개월"))
        self.assertEqual(d.meta["goal"], "모바일 결재\n업무 통합")   # 입력 그대로
        self.assertIsNone(d.template)
        self.assertEqual([x["kind"] for x in d.sections][:5], ["overview", "common", "common", "common", "requirements"])
        items = list(d.items.all())
        self.assertEqual(len(items), len(picks) + len(skel) + len(keywords))
        self.assertTrue(any(i.name == "모바일 결재" for i in items))
        self.assertEqual(len({i.req_id for i in items}), len(items))
        sk = [i for i in items if i.assist == "skeleton"]
        self.assertEqual(sorted(i.name for i in sk), sorted(t.name for t in skel))
        self.assertTrue(all(i.needs_check and i.output for i in sk))
        auth = next(i for i in items if i.name == "권한 관리")
        self.assertEqual((auth.req_id, auth.assist), ("SFR-001", "similar"))
        self.assertIn("권한 변경 이력", auth.detail)
        self.assertTrue(auth.definition and auth.output)
        self.assertTrue(any(i.category == "SER" for i in items))   # 고도화 기본 분류에 보안이 있음

    def test_scope_prefills_keywords(self):
        """4단계를 처음 열면 범위·목표에 적었는데 처음 체크된 후보에 없는 기능을 '꼭 넣을 기능'에 미리 넣음"""
        base = dict(TYPE, title="우리 ERP 고도화", org="우리공사", style_ref="",
                    scope="통합 검색 고도화\n그룹웨어 연계\n기존 데이터 이관 및 검증", goal="모바일 결재·조회 제공")
        r = self.post(**base, go="4")
        # 통합 검색: 이미 체크됨, 연계 줄·이관 줄: 다른 분류, '조회': 흔한 말
        self.assertEqual(r.context["scope_kw"], ["모바일 결재"])
        self.assertContains(r, 'value="모바일 결재"')
        self.assertEqual(r.context["res"]["missing"], ["모바일 결재"])
        # 사용자가 지우고 다시 만들면 다시 넣지 않음
        r = self.post(**base, seen4="1", cats=r.context["cats"], keywords="", go="4")
        self.assertEqual(r.context["keywords"], [])
        self.assertFalse(r.context["scope_kw"])

    def test_keyword_checks_best_candidate_only(self):
        """'꼭 넣을 기능' 하나는 가장 잘 맞는 후보 하나만 (짧은 말이 그 말이 든 후보를 모두 체크하지 않게)"""
        for i in range(2):
            self.mk(f"ERP 고도화 K{i}", ["ERP"], "고도화", [("기능 요구사항", "SFR-010", "위탁계약관리"),
                                                         ("기능 요구사항", "SFR-011", "계약 관리")])
        res = wizard.candidates("ERP", "고도화", [], ["계약"])
        hit = [r["name"] for _, _, rows in res["groups"] for r in rows if r["matched"]]
        self.assertEqual(hit, ["계약 관리"])

    def test_skeleton_can_be_unchecked(self):
        base = dict(TYPE, title="우리 ERP 고도화", org="우리공사", style_ref="")
        r = self.post(**base, go="4")
        picks = [row["key"] for _, _, rows in r.context["res"]["groups"] for row in rows if row["on"]]
        self.post(**base, seen4="1", cats=r.context["cats"], sig=r.context["sig"], pick=picks,
                  skel_sig=r.context["skel_sig"], go="create")   # 필수 골격 체크를 모두 끔
        self.assertFalse(Draft.objects.get().items.filter(assist="skeleton").exists())

    def test_skeleton_checks_matching_candidate(self):
        """필수 골격 주제에 맞는 후보가 있으면 새로 넣지 않고 그 후보를 체크 ('필수' 표시)"""
        from unittest import mock
        with mock.patch.object(wizard, "PRESELECT_SCORE", 2.0), mock.patch.object(wizard, "MIN_PICK", 0):
            res = wizard.candidates("ERP", "고도화", ["SER"], [])
        ser = {r["name"]: r for c, _, rows in res["groups"] if c == "SER" for r in rows}
        self.assertTrue(ser["개인정보 보호"]["checked"] and ser["개인정보 보호"]["must"])
        keys = [t.key for t in res["skeleton"]]
        self.assertNotIn("privacy", keys)
        self.assertIn("access", keys)
        self.assertNotIn("response", keys)   # 성능 분류를 고르지 않음

    def test_standard_template_follows_biz_type(self):
        """표준 양식: 고도화는 구축 양식, ISP·컨설팅은 컨설팅 양식 (화면 이름과 만든 초안의 장 본문)"""
        r = self.post(**TYPE, title="T", style_ref="", go="3")
        self.assertContains(r, "표준 양식(구축 양식)")
        self.create(dict(TYPE, title="구축 사업", org="우리공사", style_ref=""))
        d = Draft.objects.get(title="구축 사업")
        self.assertIn("대상 시스템 목록", d.sections[1]["body"])
        self.assertContains(self.client.get(f"/drafts/{d.pk}/"), "표준 양식(구축)")
        isp = dict(TYPE, biz_type="ISP·컨설팅")
        self.assertContains(self.post(**isp, title="T", style_ref="", go="3"), "표준 양식(컨설팅 양식)")

    def test_changed_criteria_resets_picks(self):
        base = dict(TYPE, title="T", style_ref="", seen4="1")
        r = self.post(**base, cats=["SER"], sig="old", pick=[], go="create")
        self.assertEqual(Draft.objects.count(), 0)
        self.assertContains(r, "기준이 바뀌어")

    def test_back_keeps_values(self):
        r = self.post(**TYPE, title="남는 사업명", style_ref="", go="1")
        self.assertContains(r, 'value="남는 사업명"')   # 숨은 칸으로 들고 다님

    def test_docx_export(self):
        from docx import Document as Docx
        self.create(dict(TYPE, title="워드 사업", org="우리공사", style_ref=""))
        d = Draft.objects.get()
        r = self.client.get(f"/drafts/{d.pk}/export.docx")
        self.assertEqual(r.status_code, 200)
        doc = Docx(io.BytesIO(r.content))
        text = "\n".join(c.text for t in doc.tables for row in t.rows for c in row.cells)
        self.assertIn("우리공사", text)
        self.assertIn("SFR-001", text)
        self.assertIn("권한 변경 이력", text)
        rfp = Docx(io.BytesIO(self.client.get(f"/drafts/{d.pk}/rfp.docx").content))
        paras = "\n".join(p.text for p in rfp.paragraphs)
        self.assertIn("보안 준수사항", paras)
        self.assertIn("우리공사", paras)          # {발주기관} 채움
        self.assertNotIn("{발주기관}", paras)
        self.assertIn("[확인 필요]", paras)

    def test_pdf_export_converts_same_docx(self):
        """PDF 는 Word 파일을 그대로 바꾼 것 (변환 프로그램은 테스트에서 흉내)"""
        from unittest import mock
        from urllib.parse import unquote
        self.create(dict(TYPE, title="피디에프 사업", org="우리공사", style_ref=""))
        d = Draft.objects.get()
        seen = []
        fake = lambda data: seen.append(data[:2]) or b"%PDF-1.7 fake"
        with mock.patch("pipeline.pdf_export.docx_to_pdf", side_effect=fake):
            for url, stem in ((f"/drafts/{d.pk}/rfp.pdf", "제안요청서"), (f"/drafts/{d.pk}/export.pdf", "요구사항정의서")):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r["Content-Type"], "application/pdf")
                self.assertEqual(r.content, b"%PDF-1.7 fake")
                self.assertTrue(unquote(r["Content-Disposition"]).endswith(f"{stem}_피디에프 사업.pdf"))
        self.assertEqual(seen, [b"PK", b"PK"])   # docx(zip) 를 넘김

    def test_pdf_export_without_converter_shows_message(self):
        from unittest import mock
        from . import pdf_export
        self.create(dict(TYPE, title="변환기 없음", style_ref=""))
        d = Draft.objects.get()
        with mock.patch("pipeline.pdf_export.docx_to_pdf", side_effect=pdf_export.PdfUnavailable("PDF로 바꿀 프로그램이 없습니다.")):
            r = self.client.get(f"/drafts/{d.pk}/rfp.pdf", follow=True)
        self.assertContains(r, "PDF로 바꿀 프로그램이 없습니다.")
        self.assertContains(r, "제안요청서 PDF (전체)")

    def test_draft_form_edits_meta(self):
        d = Draft.objects.create(title="T", system="ERP", owner=self.user, meta={"org": "A"})
        self.client.post(f"/drafts/{d.pk}/edit/", {"title": "T", "system": "ERP", "biz_type": "신규 구축",
                                                     "org": "", "budget": "10억", "style_ref": "", "memo": ""})
        d.refresh_from_db()
        self.assertEqual((d.biz_type, d.meta), ("신규 구축", {"budget": "10억"}))


def mock_org_names(names):
    from unittest import mock
    return mock.patch("pipeline.drafting._org_names", return_value=names)


OLD_RFP = """우리공사 옛 ERP 구축 제 안 요 청 서
목   차
Ⅰ. 사업개요 3
Ⅱ. 제안요청내용 7
Ⅲ. 보안 준수사항 20
Ⅳ. 제안서 작성요령 25
│ Ⅰ │ │ 사업개요
1. 사 업 명 : 옛 ERP 구축
2. 사업기간 : 계약일로부터 6개월
│ Ⅱ │ │ 제안요청내용
SFR-001 옛 기능
Ⅲ 보안 준수사항
○ 옛공사 보안 지침을 준수하여야 함
○ 옛 ERP 구축 산출물은 옛공사 승인 후 반출
│ 구분 │ 내용 │ 비고 │
Ⅳ. 제안서 작성요령
○ 제안서는 50쪽 이내로 작성
"""


class OutlineTests(SimpleTestCase):
    def test_roman_and_table_cell_heads_skip_toc(self):
        secs = rfpdoc.outline(OLD_RFP)
        self.assertEqual([(s["title"], s["kind"]) for s in secs],
                         [("사업개요", "overview"), ("제안요청내용", "requirements"),
                          ("보안 준수사항", "keep"), ("제안서 작성요령", "keep")])
        self.assertIn("50쪽", secs[3]["body"])

    def test_arabic_chapter_chain(self):
        text = ("1. 사업 개요\n1. 사업명\n4. 사업 목적\n가. 목적\n2. 현황\n내용\n"
                "3. 제안요청 내용\n요구\n4. 제안서 작성 요령\n작성")
        secs = rfpdoc.outline(text)
        self.assertEqual([s["title"] for s in secs], ["사업 개요", "현황", "제안요청 내용", "제안서 작성 요령"])

    # 아래 세 가지는 등록 문서에서 장을 못 찾던 모양 그대로 (기관명·연락처만 지움). P2-2
    def test_auto_numbered_heads_found_from_toc(self):
        """한글 문단 자동 번호라 본문 제목에 번호가 없음. 목차는 표 칸 한 줄에 '번호. 제목 쪽' 이 이어짐 (문서 578·587·193)"""
        text = ("제 안 요 청 서\n│ 사 업 명 │ ○○ 정보시스템 구축 │ 주관기관 │ ○○청\n목 차\n"
                "│ Ⅰ. 사업 개요 1 가. 개요 1 나. 추진배경 및 필요성 2 Ⅱ. 현황 및 개선방향 10 가. 일반 현황 10 "
                "Ⅲ. 제안요청 내용 20 가. 개요 20 Ⅳ. 제안 안내사항 30 Ⅴ. 제안서 작성요령 40\n"
                "사업 개요\nⅠ\n가. 개요\nㅇ 사업기간 180일\n현황 및 개선방향\nⅡ\n가. 일반 현황\nㅇ 조직\n"
                "│ 제안요청 내용\n가. 개요\n□ 요구사항 총괄표\n제안 안내사항\nㅇ 입찰 방법\n제안서 작성요령\nㅇ 50쪽 이내")
        secs = rfpdoc.outline(text)
        self.assertEqual([(s["title"], s["kind"]) for s in secs],
                         [("사업 개요", "overview"), ("현황 및 개선방향", "keep"), ("제안요청 내용", "requirements"),
                          ("제안 안내사항", "keep"), ("제안서 작성요령", "keep")])
        self.assertIn("50쪽", secs[4]["body"])
        self.assertFalse(rfpdoc.from_document(text)[1]["fallback"])

    # 아래 네 가지도 등록 문서에서 장을 못 찾던 모양 (2026-12-11, 기관명·연락처만 지움)
    def test_colon_tail_chapter_keeps_chain(self):
        """'3. 사업 개요 및 범위 : 과업지시서 참고'처럼 장 제목 뒤 ':' 설명 → 장 번호가 이어짐 (문서 257·366).
        '1. 사업명 : …', '2. 사업기간 : …' 처럼 ':' 항목만 이어진 것과 장 안 항목이 장 자리를 빼앗는 것은 막음 (문서 305 등)"""
        text = ("1. 제안요청 개요\n가. 목적\n2. 제안요청 일반사항\n가. 일반\n3. 사업 개요 및 범위 : 과업지시서 참고\n"
                "4 입찰 참가자격\n가. 자격\n5 입찰 및 낙찰방식\n가. 방식")
        self.assertEqual([s["title"] for s in rfpdoc.outline(text)],
                         ["제안요청 개요", "제안요청 일반사항", "사업 개요 및 범위", "입찰 참가자격", "입찰 및 낙찰방식"])
        items = "1. 사업명 : ○○ 구축\n2. 사업기간 : 6개월\n3. 사업예산 : 1억\n내용"
        self.assertEqual(rfpdoc.outline(items), [])
        text = ("1. 사업 개요\n1. 사업명 : ○○\n2. 사업기간 : 6개월\n내용\n2. 요구사항 정의\n요구\n"
                "3. 제안서 작성\n작성\n4. 기타 사항\n기타")
        self.assertEqual([s["title"] for s in rfpdoc.outline(text)], ["사업 개요", "요구사항 정의", "제안서 작성", "기타 사항"])

    def test_article_chapters(self):
        """'제1조(목적) 본 사업은 …'처럼 조로 장을 나눈 짧은 제안요청서 (문서 821·887). 다른 장이 있으면 쓰지 않음"""
        text = ("제 안 요 청 서\n제1조(목적) 본 사업은 ○○ 시스템을 구축한다.\n제2조(세부항목 시행내용)\n1) 표준 아키텍처\n"
                "제3조(주요 구축 내용)\n│ 구분 │ 프로그램목록 │\n제4조(기능요건)\n1) 일반 요건\n제5조(보안 부문)\n1) 권한 관리")
        self.assertEqual([(s["title"], s["kind"]) for s in rfpdoc.outline(text)],
                         [("목적", "overview"), ("세부항목 시행내용", "keep"), ("주요 구축 내용", "keep"),
                          ("기능요건", "requirements"), ("보안 부문", "keep")])
        with_chapters = "Ⅰ. 사업 개요\n내용\nⅡ. 제안요청 내용\n요구\nⅢ. 붙임\n제1조(목적) 계약\n제2조(정의) 용어\n제3조(기간) 기간"
        self.assertEqual([s["title"] for s in rfpdoc.outline(with_chapters)], ["사업 개요", "제안요청 내용", "붙임"])

    def test_pdf_shadow_titles_and_reversed_toc(self):
        """PDF(pypdf) 글: 입체 글씨 장 제목이 되풀이됨(문서 42·1024), 목차 번호가 제목 뒤로 감('사업개요 . Ⅰ ····· 1', 문서 791)"""
        text = ("Ⅰ 일반사항일반사항일반사항일반사항            일반사항 \n 과업의 개요1. \n"
                "Ⅱ 입찰 및 계약입찰 및 계약입찰 및 계약            입찰 및 계약 \n 입찰 참가자격2. \n"
                "Ⅲ 사업 사업 사업 사업 요구사항요구사항요구사항사업 요구사항\n 기능1. ")
        self.assertEqual([(s["title"], s["kind"]) for s in rfpdoc.outline(text)],
                         [("일반사항", "overview"), ("입찰 및 계약", "keep"), ("사업 요구사항", "requirements")])
        toc = ("목   차\n사업개요 . Ⅰ  ·····························\n사업개요      1. \n"
               " 사업 추진 방안. Ⅱ ······················ 2\n추진목표       1. \n"
               " 제안 요청 내용. Ⅲ ······················ 5\n요구사항 목록      1. \n"
               "제안안내. Ⅳ ····························· 29\n"
               "-  1 -\n 사업개요\n사업개요1. \n내용\n 사업 추진 방안\n내용\n 제안 요청 내용\n요구\n 제안안내\n안내")
        self.assertEqual([(s["title"], s["kind"]) for s in rfpdoc.outline(toc)],
                         [("사업개요", "overview"), ("사업 추진 방안", "keep"), ("제안 요청 내용", "requirements"), ("제안안내", "keep")])

    def test_toc_roman_chapters_with_arabic_sections(self):
        """목차는 로마 숫자 장 + 아라비아 숫자 절(탭으로 쪽 번호). 본문 장 제목엔 번호가 없고 절만 '2. 전환대상' (문서 701)"""
        text = ("목 차\n│ Ⅰ. 사업 개요\t3 1. 추진배경 및 필요성\t3 2. 전환대상\t3 Ⅱ. 사업 추진방안\t5 1. 추진목표\t5 "
                "Ⅲ. 제안요청 개요\t8 Ⅳ. 제안서 작성 안내\t12\n│\n사업 개요\n추진배경 및 필요성\n2. 전환대상\n"
                "3. 사업범위\n사업 추진방안\n1. 추진목표\n제안요청 개요\n요구사항\n제안서 작성 안내\n작성")
        self.assertEqual([s["title"] for s in rfpdoc.outline(text)],
                         ["사업 개요", "사업 추진방안", "제안요청 개요", "제안서 작성 안내"])

    def test_toc_with_sections_dropped(self):
        """목차에 절까지 점선·쪽 번호로 실려 목차 쪽 장 본문이 200자를 넘어도 목차로 보고 버림 (문서 321)"""
        toc = "".join(f"{n}. 항목 이름 {n}{'·' * 30} {n}\n" for n in range(1, 9))
        text = ("목   차\nⅠ. 사업개요\n" + toc + "Ⅱ. 입찰안내\n" + toc + "Ⅲ. 제안서 작성안내\n" + toc +
                "Ⅰ. 사업개요\n본문\nⅡ. 입찰안내\n본문\nⅢ. 제안서 작성안내\n본문")
        self.assertEqual([(s["title"], s["body"]) for s in rfpdoc.outline(text)],
                         [("사업개요", "본문"), ("입찰안내", "본문"), ("제안서 작성안내", "본문")])

    def test_clearest_requirements_chapter_is_rewritten(self):
        """'Ⅱ. 과업범위'와 'Ⅳ. 요구사항'이 다 요구사항 후보면 요구사항을 새로 씀. 과업범위를 새로 쓰면 원문 유지된
        요구사항 장의 옛 요구사항이 새 요구사항과 함께 두 번 나왔음 (초안 5, 2026-12-10)"""
        text = ("Ⅰ. 용역개요\n개요\nⅡ. 과업범위\n범위\nⅢ. 추진방안\n방안\nⅣ. 요구사항\n1. 요구사항 총괄표\n옛 요구사항\n"
                "Ⅴ. 보안 요구사항\n보안\nⅥ. 입찰 안내\n안내")
        secs = rfpdoc.outline(text)
        self.assertEqual([(s["title"], s["kind"]) for s in secs],
                         [("용역개요", "overview"), ("과업범위", "keep"), ("추진방안", "keep"),
                          ("요구사항", "requirements"), ("보안 요구사항", "keep"), ("입찰 안내", "keep")])
        secs, _ = rfpdoc.from_document(text)
        self.assertEqual(secs[1]["body"], "범위")      # 과업범위는 원문 그대로
        self.assertEqual(secs[3]["body"], "")          # 옛 요구사항은 남기지 않음
        # 같은 순위면 앞의 것 ('과업내용'과 '보안 요구사항')
        secs = rfpdoc.outline("Ⅰ. 사업개요\n가\nⅡ. 과업내용\n나\nⅢ. 보안 요구사항\n다")
        self.assertEqual([s["kind"] for s in secs], ["overview", "requirements", "keep"])

    def test_detail_requirements_chapter_and_appendix_chapters(self):
        """'Ⅲ 제안요청 내용'(과업 설명)과 'Ⅴ 상세 요구사항'(총괄표·상세)이 다 있으면 상세 요구사항을 새로 씀.
        붙임에 딸린 계약 특수조건의 '제1장 총칙'은 장으로 보지 않음 (ERP 통합운영 컨설팅 제안요청서 모양)"""
        text = ("│ Ⅰ │ │ 사업 개요\n개요\n│ Ⅱ │ │ 주요 현황\n현황\n│ Ⅲ │ │ 제안요청 내용\n가. 사업개요\n"
                "│ Ⅳ │ │ 추진체계 및 일정\n일정\n│ Ⅴ │ │ 상세 요구사항\n가. 요구사항 총괄표\n│ Ⅵ │ │ 제안서 작성\n작성\n"
                "│ Ⅶ │ │ 붙임 및 별지서식\n【별첨 1】\n제1장 총칙\n제1조\n제2장 산업안전보건\n제5조\n제3장 철도안전\n제9조")
        secs = rfpdoc.outline(text)
        self.assertEqual([(s["title"], s["kind"]) for s in secs],
                         [("사업 개요", "overview"), ("주요 현황", "keep"), ("제안요청 내용", "keep"),
                          ("추진체계 및 일정", "keep"), ("상세 요구사항", "requirements"), ("제안서 작성", "keep"),
                          ("붙임 및 별지서식", "keep")])
        self.assertIn("제3장 철도안전", secs[-1]["body"])

    def test_kind_of_more_titles(self):
        for t in ("사업 개관", "사업 소개", "일반사항", "배경"):
            self.assertEqual(rfpdoc.kind_of(t), "overview", t)
        for t in ("제안 요건", "제안요청 범위", "사업 세부 내용", "세부 사업내용", "과업 세부내용", "사업수행 세부내역",
                  "사업 추진내용"):
            self.assertEqual(rfpdoc.kind_of(t), "requirements", t)
        # '제안 일반사항'·'주요 사업내용'(개요 안의 절)은 그대로 원문 유지
        for t in ("제안 일반사항", "주요 사업내용", "입찰 안내"):
            self.assertEqual(rfpdoc.kind_of(t), "keep", t)

    def test_from_document_keeps_old_names(self):
        secs, note = rfpdoc.from_document(OLD_RFP)
        self.assertIn("옛공사 보안 지침", secs[2]["body"])   # 바로 바꾸지 않음 (초안 화면에서 한 곳씩)
        self.assertEqual(secs[0]["body"], "")   # 새로 쓰는 장의 원문은 저장하지 않음

    def test_name_spots_step_by_step(self):
        from pipeline.docs import layout
        secs, _ = rfpdoc.from_document(OLD_RFP)
        secs[3]["body"] += "\n" + layout.encode(1, 2, [{"r": 0, "c": 0, "t": "발주"}, {"r": 0, "c": 1, "t": "옛공사 옛공사"}])
        pairs = rfpdoc.rename_pairs([("옛공사", "새공사"), ("옛 ERP 구축", "새 ERP 고도화"), ("공사", "새공사"), ("", "x")])
        self.assertEqual(pairs, [("옛 ERP 구축", "새 ERP 고도화"), ("옛공사", "새공사")])   # 새 값 안에 든 '공사'는 뺌
        spots = rfpdoc.name_spots(secs, pairs)
        self.assertEqual([(sp["old"], sp["table"]) for sp in spots],
                         [("옛공사", False), ("옛 ERP 구축", False), ("옛공사", False), ("옛공사", True), ("옛공사", True)])
        self.assertEqual(spots[0]["after"], " 보안 지침을 준수하여야 함")
        # 표 칸의 첫 '옛공사'는 건너뛰고 둘째를 바꿈: 건너뛴 곳은 다시 나오지 않음
        skips = [spots[3]["key"]]
        self.assertTrue(rfpdoc.replace_spot(secs, spots[4]["key"], "새공사"))
        self.assertFalse(rfpdoc.replace_spot(secs, spots[4]["key"], "새공사"))   # 이미 바뀐 자리
        # 앞쪽을 길이가 다른 값으로 바꾸면 같은 칸 뒤쪽의 건너뛴 위치가 따라 움직임
        skips = [spots[4]["key"][:3] + [7, "새공사"]]
        self.assertTrue(rfpdoc.replace_spot(secs, spots[3]["key"], "우리 새공사"))
        self.assertEqual(rfpdoc.after_replace(skips, spots[3]["key"], "우리 새공사", pairs)[0][3], 10)
        cell = layout.decode(secs[3]["body"].split("\n")[-1])["cells"][1]["t"]
        self.assertEqual(cell, "우리 새공사 새공사")
        self.assertEqual(len(rfpdoc.name_spots(secs, pairs, [spots[0]["key"]])), 2)
        # 이름(글)으로 건너뛰면 그 이름은 어디서든 나오지 않음, 한 곳 주소와 섞여도 됨
        left = rfpdoc.name_spots(secs, pairs, ["옛공사", spots[1]["key"]])
        self.assertEqual([sp["old"] for sp in left], [])
        self.assertEqual(rfpdoc.after_replace(["옛공사"], spots[1]["key"], "새 ERP", pairs), ["옛공사"])

    def test_no_outline_falls_back_to_standard(self):
        secs, note = rfpdoc.from_document("목차 없는 글")
        self.assertTrue(note["fallback"])
        self.assertEqual(secs[0]["kind"], "overview")


@override_settings(STYLE_REF="", OUR_ORG="")
class TemplateWizardTests(WizardTests):
    """쓰던 제안요청서(DB에서 고르기·올리기)를 양식으로"""

    def old_doc(self):
        p = Project.objects.create(key="old", name="옛 ERP 구축", demand_org="옛공사", fields=["ERP"])
        n = Notice.objects.create(source=Source.MANUAL, notice_no="OLD", title="옛 ERP 구축", org="옛공사",
                                  demand_org="옛공사", project=p)
        return Document.objects.create(notice=n, file_name="old.hwp", kind=Document.Kind.RFP, text=OLD_RFP)

    def test_db_template_full_rfp_docx(self):
        from docx import Document as Docx
        d0 = self.old_doc()
        r = self.post(seen1="1", system="ERP", biz_type="고도화", seen2="1", source="db", doc=str(d0.pk), go="3")
        self.assertContains(r, "원문 유지")
        base = dict(TYPE, source="db", doc=str(d0.pk), title="새 ERP 고도화", org="새공사", background="노후화")
        r = self.create(base)
        d = Draft.objects.get()
        self.assertRedirects(r, f"/drafts/{d.pk}/names/", fetch_redirect_response=False)
        self.assertIn("옛공사 보안 지침", d.sections[2]["body"])   # 아직 안 바꿈
        self.replace_all_names(d)
        self.assertEqual(d.template, d0)
        self.assertEqual([s["kind"] for s in d.sections], ["overview", "requirements", "keep", "keep"])
        r = self.client.get(f"/drafts/{d.pk}/")
        self.assertContains(r, "제안요청서 목차")
        self.assertContains(r, "비어 있는 절: 사업 목표")
        r = self.client.get(f"/drafts/{d.pk}/rfp.docx")
        doc = Docx(io.BytesIO(r.content))
        text = "\n".join(p.text for p in doc.paragraphs)
        cells = "\n".join(c.text for t in doc.tables for row in t.rows for c in row.cells)
        self.assertIn("제 안 요 청 서", text)
        self.assertIn("Ⅲ. 보안 준수사항", text)
        self.assertIn("새공사 보안 지침", text)
        self.assertNotIn("옛공사", text)
        self.assertIn("노후화", text)                 # 입력 그대로
        self.assertIn("[작성 필요]", text)           # 비어 있는 사업 목표
        self.assertIn("구분 | 내용 | 비고", text)    # 원문 표 줄
        self.assertIn("새 ERP 고도화", cells)        # 기본 정보 표
        self.assertIn("SFR-001", cells)

    def test_upload_template(self):
        from unittest import mock
        from django.core.files.uploadedfile import SimpleUploadedFile
        f = SimpleUploadedFile("우리 옛 제안요청서.hwp", b"fake-hwp-bytes")
        with mock.patch("pipeline.docs.extract.extract_file", return_value=OLD_RFP):
            r = self.client.post("/drafts/wizard/", dict(seen1="1", system="ERP", biz_type="고도화", seen2="1",
                                                         source="upload", go="3", file=f))
        self.assertContains(r, "3. 기본정보 입력")
        self.assertContains(r, "양식: <b>옛 ERP 구축</b>")      # 올린 파일이 양식 (원문의 사업명으로 등록)
        d = Document.objects.get(file_name__endswith="우리 옛 제안요청서.hwp")
        self.assertEqual(d.kind, Document.Kind.RFP)
        self.assertContains(r, f'name="doc" value="{d.pk}"')   # 다음 단계부터는 등록된 문서로 들고 다님

    def test_upload_pdf_layout_pending(self):
        """올린 PDF 의 표 모양을 백그라운드로 만드는 중: 3단계는 검색용 글로 본 목차(표준 양식으로 대신) 대신 '읽는 중' 안내,
        4단계는 목차가 바뀔 수 있다고 알림. 초안 만들기는 잠깐 기다린 뒤 '칸 | 칸' 줄로 만들고 알림"""
        from unittest import mock
        from django.core.files.uploadedfile import SimpleUploadedFile
        from . import store, views
        self.addCleanup(store._PENDING.clear)
        flat = "사 업 명 : 옛 PDF 사업\n장 제목이 없는 글"
        with override_settings(LAYOUT_BACKGROUND=True), \
                mock.patch("pipeline.docs.extract.extract_file", return_value=flat), \
                mock.patch("pipeline.docs.extract.head_text", return_value=flat), \
                mock.patch.object(store._LAYOUT_POOL, "submit") as submit, \
                mock.patch.object(views, "LAYOUT_WAIT", 0.01), \
                mock.patch("pipeline.store.transaction.on_commit", side_effect=lambda fn: fn()):
            # 실제 서버는 올리기 트랜잭션이 끝나면 바로(3단계 화면을 만들기 전에) on_commit 이 돎.
            # 테스트는 바깥 테스트 트랜잭션 때문에 미뤄지므로 바로 돌게 함
            r = self.client.post("/drafts/wizard/", dict(seen1="1", system="ERP", biz_type="고도화", seen2="1",
                                                         source="upload", go="3",
                                                         file=SimpleUploadedFile("옛.pdf", b"%PDF-1.4 x")))
            submit.assert_called_once()
            self.assertContains(r, "표 모양을 읽는 중")
            self.assertNotContains(r, "목차를 찾지 못해")
            self.assertNotContains(r, "원본 파일이 남아 있지 않거나")
            d0 = r.context["doc"]
            base = dict(TYPE, source="db", doc=str(d0.pk), title="새 사업", org="새공사")
            r = self.post(**base, go="4")
            self.assertContains(r, "목차가 바뀔 수 있습니다")
            r = self.create(base)
        self.assertEqual(Draft.objects.count(), 1)
        self.assertIn("표 모양을 아직 만드는 중", " ".join(str(m) for m in r.wsgi_request._messages))

    def test_new_pick_beats_previous_pick(self):
        d0 = self.old_doc()
        d1 = Document.objects.create(notice=d0.notice, file_name="other.hwp", kind=Document.Kind.RFP, text=OLD_RFP + " ")
        # 앞에서 d0 를 골랐다가 다시 찾아 d1 을 고름: 두 값이 같이 와도 새로 고른 것(라디오 하나뿐)이 양식
        r = self.post(seen1="1", system="ERP", biz_type="고도화", seen2="1", source="db", doc=str(d0.pk), q="없는말", go="2")
        self.assertEqual(r.content.decode().count('name="doc"'), 1)   # 고른 문서는 체크된 라디오 한 줄로만
        self.assertContains(r, f'value="{d0.pk}" id="doc-{d0.pk}" checked')
        r = self.post(seen1="1", system="ERP", biz_type="고도화", seen2="1", source="db", doc=str(d1.pk), go="3")
        self.assertEqual(r.context["doc"], d1)

    def test_upload_replaces_old_title_from_text(self):
        from unittest import mock
        from django.core.files.uploadedfile import SimpleUploadedFile
        with mock.patch("pipeline.docs.extract.extract_file", return_value=OLD_RFP):
            r = self.client.post("/drafts/wizard/", dict(seen1="1", system="ERP", biz_type="고도화", seen2="1",
                                                         source="upload", go="3",
                                                         file=SimpleUploadedFile("01_제안요청서.hwp", b"x")))
        d0 = r.context["doc"]
        self.assertEqual(d0.notice.title, "옛 ERP 구축")   # 파일 이름이 아니라 원문의 사업명으로 등록
        self.create(dict(TYPE, source="db", doc=str(d0.pk), title="새 ERP 고도화", org="새공사"))
        from docx import Document as Docx
        d = Draft.objects.get()
        self.replace_all_names(d)
        text = "\n".join(p.text for p in Docx(io.BytesIO(self.client.get(f"/drafts/{d.pk}/rfp.docx").content)).paragraphs)
        self.assertNotIn("옛 ERP 구축", text)
        self.assertIn("새 ERP 고도화 산출물", text)

    def replace_all_names(self, d):
        """이름 바꾸기 화면에서 '바꾸고 다음'만 눌러 끝까지"""
        for _ in range(20):
            r = self.client.get(f"/drafts/{d.pk}/names/")
            if r.context["spot"] is None:
                break
            self.client.post(f"/drafts/{d.pk}/names/", {"action": "replace", "key": r.context["key"],
                                                         "new": r.context["spot"]["new"]})
        self.assertContains(r, "바꿀 곳이 더 없습니다")

    def test_names_review_skip_edit_and_reset(self):
        d0 = self.old_doc()
        self.create(dict(TYPE, source="db", doc=str(d0.pk), title="새 ERP 고도화", org="새공사"))
        d = Draft.objects.get()
        url = f"/drafts/{d.pk}/names/"
        r = self.client.get(url)
        self.assertContains(r, "남은 곳 3곳")
        self.assertContains(r, "<mark>옛공사</mark>")
        self.assertContains(self.client.get(f"/drafts/{d.pk}/"), "바꿀 옛 이름이 3곳")
        self.client.post(url, {"action": "skip", "key": r.context["key"]})          # 첫 곳은 그대로
        r = self.client.get(url)
        self.assertContains(r, "남은 곳 2곳")
        self.assertEqual(r.context["spot"]["old"], "옛 ERP 구축")
        self.client.post(url, {"action": "replace", "key": r.context["key"], "new": "고친 사업명"})   # 새 값을 고쳐서
        r = self.client.post(url, {"action": "replace", "key": r.context["key"], "new": "x"})  # 이미 바뀐 곳: 다시 찾음
        self.assertEqual(r.status_code, 302)
        d.refresh_from_db()
        body = d.sections[2]["body"]
        self.assertIn("옛공사 보안 지침", body)
        self.assertIn("고친 사업명 산출물", body)
        self.assertNotIn("x 산출물", body)
        r = self.client.get(url)
        self.assertContains(r, "건너뛴 곳 1곳")
        self.client.post(url, {"action": "all", "key": r.context["key"], "new": "새공사"})
        r = self.client.get(url)
        self.assertContains(r, "바꿀 곳이 더 없습니다")
        self.client.post(url, {"action": "reset"})
        self.assertContains(self.client.get(url), "남은 곳 1곳")    # 건너뛴 곳을 다시 봄

    def test_names_new_value_containing_old_is_replaced_once(self):
        d0 = self.old_doc()
        self.create(dict(TYPE, source="db", doc=str(d0.pk), title="새 ERP 고도화", org="새공사"))
        d = Draft.objects.get()
        self.assertEqual(d.old_names[-1], ["옛공사", "org"])   # 양식 문서의 옛 이름을 초안에 저장
        url = f"/drafts/{d.pk}/names/"
        r = self.client.get(url)
        self.client.post(url, {"action": "all", "key": r.context["key"], "new": "옛공사\n 본사"})
        d.refresh_from_db()
        body = d.sections[2]["body"]
        self.assertEqual(body.count("옛공사 본사"), 2)
        self.assertNotIn("본사 본사", body)
        self.assertEqual(self.client.get(url).context["spot"]["old"], "옛 ERP 구축")   # 바꾼 곳은 다시 안 나옴

    def test_names_keep_name_everywhere(self):
        d0 = self.old_doc()
        self.create(dict(TYPE, source="db", doc=str(d0.pk), title="새 ERP 고도화", org="새공사"))
        d = Draft.objects.get()
        url = f"/drafts/{d.pk}/names/"
        r = self.client.get(url)
        self.assertEqual(r.context["spot"]["old"], "옛공사")
        self.client.post(url, {"action": "keep", "key": r.context["key"]})   # '옛공사'는 어디서든 그대로
        r = self.client.get(url)
        self.assertContains(r, "남은 곳 1곳")
        self.assertEqual(r.context["spot"]["old"], "옛 ERP 구축")
        self.assertEqual(r.context["kept"], [("옛공사", 2)])
        self.assertContains(self.client.get(f"/drafts/{d.pk}/"), "바꿀 옛 이름이 1곳")
        self.client.post(url, {"action": "replace", "key": r.context["key"], "new": "새 ERP 고도화"})
        r = self.client.get(url)
        self.assertContains(r, "바꿀 곳이 더 없습니다")
        d.refresh_from_db()
        self.assertEqual(d.sections[2]["body"].count("옛공사"), 2)
        self.client.post(url, {"action": "unkeep", "name": "옛공사"})       # 다시 바꾸기
        self.assertContains(self.client.get(url), "남은 곳 2곳")

    def test_names_review_needs_editor(self):
        d0 = self.old_doc()
        self.create(dict(TYPE, source="db", doc=str(d0.pk), title="새 사업", org="새공사"))
        d = Draft.objects.get()
        from django.contrib.auth.models import User
        other = User.objects.create_user("viewer2", password="pw-test-only")
        DraftMember.objects.create(draft=d, user=other, role=DraftRole.VIEWER)
        self.client.force_login(other)
        self.assertEqual(self.client.get(f"/drafts/{d.pk}/names/").status_code, 403)

    def test_foreign_org_warning(self):
        d0 = self.old_doc()
        self.create(dict(TYPE, source="db", doc=str(d0.pk), title="새 사업", org="새공사"))
        d = Draft.objects.get()
        d.sections[2]["body"] += "\n옛공사 정보화팀 담당"
        d.meta = {}   # 기관을 비우면 옛공사가 바뀌지 않고 남음
        d.save()
        with mock_org_names(["옛공사"]):
            self.assertContains(self.client.get(f"/drafts/{d.pk}/"), "다른 기관 이름이 남아 있습니다: 옛공사")

    def test_upload_without_file_stays(self):
        r = self.post(seen1="1", system="ERP", biz_type="고도화", seen2="1", source="upload", go="3")
        self.assertContains(r, "파일을 올리거나")


class StandardTemplateTests(SimpleTestCase):
    def test_standard_is_main_template_without_source_org(self):
        """표준 양식 = 기본 양식(main.json, 2026-12-10 ERP 통합운영 컨설팅 제안요청서에서 만듦)"""
        secs = rfpdoc.standard()
        self.assertEqual([(s["title"], s["kind"]) for s in secs],
                         [("사업 개요", "overview"), ("주요 현황", "common"), ("제안요청 내용", "common"),
                          ("추진체계 및 일정", "common"), ("상세 요구사항", "requirements"), ("제안서 작성", "common"),
                          ("안내사항 및 제안서 평가", "common"), ("보안 준수사항", "common"), ("기타 사항", "common"),
                          ("붙임 및 별지서식", "common")])
        body = "\n".join(s.get("body", "") for s in secs)
        from pipeline.rfp_template.build.main_template import leftovers
        from .docs import layout
        flat = "\n".join(layout.flat(x) for x in body.split("\n"))
        self.assertEqual(leftovers(flat), {})
        import hashlib
        from unittest import mock
        with mock.patch("pipeline.rfp_template.build.main_template.PERSON_SHA256",
                        {hashlib.sha256("홍길동".encode()).hexdigest()}):
            self.assertEqual(len(leftovers("담당 홍길동차장 02-123-4567 a.b@x.kr")), 3)   # 이름·전화·메일
        for key in ("{발주기관}", "{사업명}", "{사업기간}", "{사업예산}", "{계약방식}", "{담당부서}", "{담당자}", "{연락처}"):
            self.assertIn(key, body)
        self.assertIn("[작성 필요:", secs[1]["body"])             # 주요 현황은 작성 안내만
        self.assertIn("[확인 필요] 3) 하도급 제한 사항", body)    # 사업마다 다른 조항

    def test_build_reproduces_main_json(self):
        """원본(로컬 99_참고자료/기본양식_원본)이 있으면 만들기 결과가 저장소의 main.json 과 같아야 함"""
        from django.conf import settings
        from pipeline.management.commands.build_main_template import DEFAULT_SRC, build_from
        src = settings.BASE_DIR / DEFAULT_SRC
        if not src.exists():
            self.skipTest(f"원본 없음: {src}")
        text, left = build_from(src)
        self.assertEqual({w: n for w, n in left.items() if n}, {})
        self.assertEqual(text, rfpdoc.TEMPLATE_PATH.read_text(encoding="utf-8"))

    def test_template_by_biz_type(self):
        """ISP·컨설팅은 컨설팅 양식(main.json), 나머지·모를 때는 구축 양식(construct.json). 둘 다 원본 흔적 없음"""
        from pipeline.rfp_template.build import construct_template, main_template
        from .docs import layout
        self.assertEqual(rfpdoc.template_kind("ISP·컨설팅"), "consult")
        for biz in ("신규 구축", "고도화", "유지보수·운영", ""):
            self.assertEqual(rfpdoc.template_kind(biz), "construct")
        consult, construct = rfpdoc.standard("ISP·컨설팅"), rfpdoc.standard("고도화")
        self.assertEqual([s["title"] for s in consult], [s["title"] for s in construct])   # 장 구성은 같음
        self.assertIn("가. 대상 시스템 목록", construct[1]["body"])                     # 구축: 시스템 목록 절
        self.assertNotIn("대상 시스템 목록", consult[1]["body"])
        self.assertIn("월별 일정", layout.flat(construct[3]["body"]))                    # 구축: 월별 일정표 예시
        for secs, mod in ((consult, main_template), (construct, construct_template)):
            body = "\n".join(layout.flat(x) for c in secs for x in c.get("body", "").split("\n"))
            self.assertEqual(mod.leftovers(body), {})
            for key in ("{발주기관}", "{사업명}", "{담당자}", "{연락처}"):
                self.assertIn(key, body)
        self.assertIn("유사분야 실적(소프트웨어개발 실적만 인정) : [작성 필요: 인정할 실적]",
                      "\n".join(layout.flat(x) for x in construct[6]["body"].split("\n")))

    def test_build_reproduces_construct_json(self):
        """원본(로컬 99_참고자료/기본양식_원본/구축_제안요청서.hwpx.src)이 있으면 만들기 결과가 construct.json 과 같아야 함"""
        from django.conf import settings
        from pipeline.management.commands.build_main_template import SOURCES, build_from
        src = settings.BASE_DIR / SOURCES["construct"][0]
        if not src.exists():
            self.skipTest(f"원본 없음: {src} (manage.py korail_fetch --bid 9255692-00)")
        text, left = build_from(src, "construct")
        self.assertEqual({w: n for w, n in left.items() if n}, {})
        self.assertEqual(text, rfpdoc.CONSTRUCT_PATH.read_text(encoding="utf-8"))

    def test_fill_placeholders(self):
        from types import SimpleNamespace
        d = SimpleNamespace(title="새 사업", meta={"org": "우리공사", "manager_name": "홍길동"})
        got = rfpdoc.fill("{발주기관} {사업명} {담당자} {연락처}", d)
        self.assertEqual(got, "우리공사 새 사업 홍길동 [작성 필요: 연락처]")
        d.meta.update(budget="1억 원", contract_method="협상에 의한 계약")
        self.assertEqual(rfpdoc.fill("{사업예산} / {계약방식}", d), "1억 원 / 협상에 의한 계약")

    def test_build_reproduces_standard_json(self):
        """원본(로컬 99_참고자료/표준양식_원본)이 있으면 만들기 스크립트 결과가 저장소의 standard.json 과 같아야 함"""
        from django.conf import settings
        from pipeline.management.commands.build_standard_template import DEFAULT_SRC
        from pipeline.rfp_template.build import source, template, xhtml_layout
        src = settings.BASE_DIR / DEFAULT_SRC
        if source.check(src):
            self.skipTest(f"원본 없음: {src} (manage.py build_standard_template 로 내려받음)")
        data, left = template.build(xhtml_layout.convert(source.read_pages(src)))
        self.assertEqual({w: n for w, n in left.items() if n}, {})
        self.assertEqual(template.dumps(data), rfpdoc.STANDARD_2022_PATH.read_text(encoding="utf-8"))

    def test_viewer_empty_row_kept_in_table_not_in_lines(self):
        """글 없는 행도 표에는 남김: 빼면 그 행에 걸친 행 병합 칸이 아래 칸과 겹쳐 Word·LibreOffice 에서 아래 칸이 사라짐
        (표준 양식 '누출금지 정보' 상자). 줄 목록(장 범위 줄 번호)에는 글 있는 행만"""
        from pipeline.rfp_template.build.xhtml_layout import convert
        html = ('<table><tr><td></td><td rowspan="2">제목</td><td></td></tr>'
                '<tr><td></td><td></td></tr>'
                '<tr><td colspan="3">내용</td></tr></table>')
        got = convert([html])
        self.assertEqual([x["line"] for x in got["lines"]], ["│  │ 제목 │  │", "│ 내용 │"])
        t = got["tables"][0]
        self.assertEqual(t["nr"], 3)
        self.assertIn((2, 0, 1, 3, "내용"), [(c["r"], c["c"], c["rs"], c["cs"], c["t"]) for c in t["cells"]])
        self.assertEqual(convert(["<table><tr><td> </td></tr></table>"])["tables"], [])   # 글 없는 표는 표 번호를 안 씀

    def test_cell_style_from_viewer_td(self):
        from pipeline.rfp_template.build.xhtml_layout import cell_style
        got = cell_style("background-color:#000080; border-left:#999999 1.00pt dotted; border-top:1.00pt solid;"
                         " border-right:none; border-bottom:#000000 2.00pt double")
        self.assertEqual(got, {"bg": "000080", "bd": [["dotted", 0.5, "999999"], ["single", 0.5, "000000"],
                                                       None, ["double", 2.0, "000000"]]})
        self.assertEqual(cell_style("background-color:#ffffff; border-left:1pt solid; border-top:1pt solid;"
                                    " border-right:1pt solid; border-bottom:1pt solid"), {})


HWPX_SECTION = """<?xml version="1.0" encoding="UTF-8"?>
<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">
 <hp:p><hp:run><hp:t>Ⅲ. 보안 준수사항</hp:t></hp:run></hp:p>
 <hp:p><hp:run><hp:t>표 앞 문단</hp:t><hp:tbl rowCnt="2" colCnt="2">
  <hp:tr>
   <hp:tc><hp:subList><hp:p><hp:run><hp:t>구분</hp:t></hp:run></hp:p></hp:subList><hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="2"/><hp:cellSz width="3000" height="1000"/></hp:tc>
   <hp:tc><hp:subList><hp:p><hp:run><hp:t>첫 줄</hp:t></hp:run></hp:p><hp:p><hp:run><hp:t>둘째 줄</hp:t></hp:run></hp:p></hp:subList><hp:cellAddr colAddr="1" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/><hp:cellSz width="9000" height="1000"/></hp:tc>
  </hp:tr>
  <hp:tr>
   <hp:tc><hp:subList><hp:p><hp:run><hp:t>아래</hp:t></hp:run></hp:p></hp:subList><hp:cellAddr colAddr="1" rowAddr="1"/><hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc>
  </hp:tr>
 </hp:tbl></hp:run></hp:p>
 <hp:p><hp:run><hp:t>표 뒤 문단</hp:t></hp:run></hp:p>
</hs:sec>"""


class LayoutTests(SimpleTestCase):
    def test_encode_flat_map(self):
        from .docs import layout
        line = layout.encode(1, 2, [{"r": 0, "c": 0, "rs": 1, "cs": 1, "t": "Ⅰ"}, {"r": 0, "c": 1, "rs": 1, "cs": 1, "t": "사업개요"}])
        self.assertEqual(layout.flat(line), "│ Ⅰ │ 사업개요 │")
        self.assertEqual(layout.flat("그냥 줄"), "그냥 줄")
        got = layout.decode(layout.map_text(line, lambda t: t.replace("사업", "새")))
        self.assertEqual(got["cells"][1]["t"], "새개요")

    def test_table_box_heading_found(self):
        from .docs import layout
        box = lambda n, t: layout.encode(1, 3, [{"r": 0, "c": 0, "t": n}, {"r": 0, "c": 1, "t": ""}, {"r": 0, "c": 2, "t": t}])
        text = "\n".join([box("Ⅰ", "사업개요"), "개요", box("Ⅱ", "제안요청 내용"), "요구", box("Ⅲ", "보안"), "보안 글"])
        self.assertEqual([s["title"] for s in rfpdoc.outline(text)], ["사업개요", "제안요청 내용", "보안"])

    def test_hwpx_layout(self):
        import tempfile
        import zipfile
        from pathlib import Path
        from .docs import layout
        from .docs.extract import layout_file
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.hwpx"
            with zipfile.ZipFile(f, "w") as z:
                z.writestr("Contents/section0.xml", HWPX_SECTION)
            lines = layout_file(f).splitlines()
        self.assertEqual(lines[0], "Ⅲ. 보안 준수사항")
        self.assertEqual(lines[1], "표 앞 문단")
        t = layout.decode(lines[2])
        self.assertEqual((t["nr"], t["nc"]), (2, 2))
        self.assertIn({"r": 0, "c": 0, "rs": 2, "cs": 1, "t": "구분"}, t["cells"])
        self.assertIn({"r": 0, "c": 1, "rs": 1, "cs": 1, "t": "첫 줄\n둘째 줄"}, t["cells"])
        self.assertEqual(lines[3], "표 뒤 문단")
        self.assertEqual(t["w"], [30.0, 90.0])   # 칸 너비(HWPUNIT) → 열 너비(pt)

    def test_col_widths_from_spans(self):
        from .docs import layout
        cells = [{"r": 0, "c": 0, "cs": 2, "w": 100}, {"r": 0, "c": 2, "cs": 1, "w": 50},
                 {"r": 1, "c": 0, "cs": 1, "w": 30}, {"r": 1, "c": 1, "cs": 2, "w": 120}]
        self.assertEqual(layout.col_widths(cells, 3), [30, 70, 50])
        self.assertIsNone(layout.col_widths([{"r": 0, "c": 0, "cs": 1}], 1))   # 너비 정보 없음

    def test_col_widths_fewest_unknown_first(self):
        """행 전체 병합 칸(모르는 열 2개)이 먼저 나와도 똑같이 나누지 않고, 한 열만 모르는 칸으로 정확히 정함.
        실제 HWPX 별지 서식(이의신청서): 전에는 [8.5, 230.1, 230.1, 11.3] → 315.2 칸이 238.6 으로 그려짐"""
        from .docs import layout
        cells = [{"r": 0, "c": 0, "cs": 4, "w": 480.1},
                 {"r": 1, "c": 0, "cs": 2, "w": 315.2}, {"r": 1, "c": 2, "cs": 2, "w": 164.8},
                 {"r": 2, "c": 0, "cs": 1, "w": 8.5}, {"r": 2, "c": 1, "cs": 2, "w": 460.2}, {"r": 2, "c": 3, "cs": 1, "w": 11.3}]
        got = layout.col_widths(cells, 4)
        for w, want in zip(got, [8.5, 306.7, 153.5, 11.3]):
            self.assertAlmostEqual(w, want, delta=0.2)   # 원본 칸 너비의 반올림 차이

    def _hwpx_lines(self, section: str) -> list[str]:
        import tempfile
        import zipfile
        from pathlib import Path
        from .docs.extract import layout_file
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.hwpx"
            with zipfile.ZipFile(f, "w") as z:
                z.writestr("Contents/section0.xml", section)
            return layout_file(f).splitlines()

    def test_hwpx_nested_table_once(self):
        """칸 안의 표: 글이 한 번만(전에는 안쪽 표 문단 + '│' 줄로 두 번), 놓인 자리에 행마다 한 줄.
        칸 가로 정렬·글자 모양은 바깥 칸 문단에서 (안쪽 표 문단에서 가져오지 않음)"""
        from .docs import layout
        inner = ('<hp:tbl rowCnt="2" colCnt="2">'
                 '<hp:tr><hp:tc><hp:subList><hp:p paraPrIDRef="9"><hp:run charPrIDRef="9"><hp:t>등급</hp:t></hp:run></hp:p></hp:subList>'
                 '<hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc>'
                 '<hp:tc><hp:subList><hp:p><hp:run><hp:t>점수</hp:t></hp:run></hp:p></hp:subList>'
                 '<hp:cellAddr colAddr="1" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc></hp:tr>'
                 '<hp:tr><hp:tc><hp:subList><hp:p><hp:run><hp:t>사업명 :</hp:t></hp:run></hp:p>'
                 '<hp:p><hp:run><hp:t>업체명 :</hp:t></hp:run></hp:p></hp:subList>'
                 '<hp:cellAddr colAddr="0" rowAddr="1"/><hp:cellSpan colSpan="2" rowSpan="1"/></hp:tc></hp:tr></hp:tbl>')
        section = HWPX_SECTION.replace(
            "<hp:p><hp:run><hp:t>첫 줄</hp:t></hp:run></hp:p>",
            f"<hp:p><hp:run><hp:t>첫 줄</hp:t>{inner}</hp:run></hp:p>")
        header = ('<hh:head xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"><hh:refList>'
                  '<hh:charProperties><hh:charPr id="9" height="2000" textColor="#FF0000"><hh:bold/></hh:charPr></hh:charProperties>'
                  '<hh:paraProperties><hh:paraPr id="9"><hh:align horizontal="CENTER"/></hh:paraPr></hh:paraProperties>'
                  '</hh:refList></hh:head>')
        import tempfile
        import zipfile
        from pathlib import Path
        from .docs.extract import layout_file
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.hwpx"
            with zipfile.ZipFile(f, "w") as z:
                z.writestr("Contents/header.xml", header)
                z.writestr("Contents/section0.xml", section)
            lines = layout_file(f).splitlines()
        t = layout.decode(lines[2])
        cell = next(c for c in t["cells"] if (c["r"], c["c"]) == (0, 1))
        self.assertEqual(cell["t"], "첫 줄\n등급 │ 점수\n사업명 :\n업체명 :\n둘째 줄")
        self.assertFalse({"al", "fg", "b", "sz"} & set(cell))   # 안쪽 표 '등급' 칸의 모양이 바깥 칸으로 오지 않음
        # 안쪽 표 모양은 'tb' 로: 칸 글 2번째 줄(at=1)부터, 2행 2열
        (e,) = layout.inner_tables(cell)
        self.assertEqual((e["at"], e["tbl"]["nr"], e["tbl"]["nc"]), (1, 2, 2))

    def _nested_cell(self):
        inner = {"nr": 2, "nc": 2, "cells": [{"r": 0, "c": 0, "t": "등급"}, {"r": 0, "c": 1, "t": "옛공사 점수"},
                                             {"r": 1, "c": 0, "t": "S"}, {"r": 1, "c": 1, "t": "90"}]}
        from .docs import layout
        return {"r": 0, "c": 0, "rs": 1, "cs": 1,
                "t": "앞 옛공사\n" + layout.inner_text(inner["cells"]) + "\n뒤", "tb": [{"at": 1, "tbl": inner}]}

    def test_inner_table_follows_text_edits(self):
        """자리표시 채우기(map_text)·옛 이름 바꾸기(replace_spot)가 칸 안의 표 글도 같이 바꿔 표가 남음.
        't' 만 바꾼 경우(맞지 않음)에는 표를 버리고 줄 글로"""
        from .docs import layout
        line = layout.encode(1, 1, [self._nested_cell()])
        c = layout.decode(layout.map_text(line, lambda s: s.replace("옛공사", "새공사")))["cells"][0]
        (e,) = layout.inner_tables(c)
        self.assertEqual(e["tbl"]["cells"][1]["t"], "새공사 점수")
        # 옛 이름 바꾸기: 안쪽 표 줄에 있는 자리 하나만
        secs = [{"title": "보안", "kind": "keep", "body": line}]
        at = layout.decode(line)["cells"][0]["t"].index("옛공사 점수")
        self.assertTrue(rfpdoc.replace_spot(secs, [0, 0, 0, at, "옛공사"], "새공사"))
        c = layout.decode(secs[0]["body"])["cells"][0]
        self.assertEqual(c["t"].split("\n")[0], "앞 옛공사")             # 다른 자리는 그대로
        self.assertEqual(layout.inner_tables(c)[0]["tbl"]["cells"][1]["t"], "새공사 점수")
        # 글만 바뀌어 맞지 않으면 안쪽 표는 무시 (inner_tables 빈 목록, map 하면 키도 빠짐)
        broken = dict(self._nested_cell(), t="전혀 다른 글")
        self.assertEqual(layout.inner_tables(broken), [])
        self.assertNotIn("tb", layout.decode(layout.map_text(layout.encode(1, 1, [broken]), str))["cells"][0])

    def test_hwpx_runs(self):
        """칸 안 글자 모양이 부분마다 다르면 'rn' (공백뿐인 부분은 모양 없음 → 앞에 붙음). 하나뿐이면 없음"""
        import tempfile
        import zipfile
        from pathlib import Path
        from .docs import layout
        from .docs.extract import layout_file
        header = ('<hh:head xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"><hh:refList><hh:charProperties>'
                  '<hh:charPr id="1" height="1100"/><hh:charPr id="2" height="900"><hh:bold/></hh:charPr>'
                  '<hh:charPr id="3" height="2000"/></hh:charProperties></hh:refList></hh:head>')
        section = HWPX_SECTION.replace(
            "<hp:p><hp:run><hp:t>첫 줄</hp:t></hp:run></hp:p>",
            '<hp:p><hp:run charPrIDRef="1"><hp:t>데이터 요구사항</hp:t></hp:run><hp:run charPrIDRef="3"><hp:t> </hp:t></hp:run>'
            '<hp:run charPrIDRef="2"><hp:t>(Data)</hp:t></hp:run></hp:p>')
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.hwpx"
            with zipfile.ZipFile(f, "w") as z:
                z.writestr("Contents/header.xml", header)
                z.writestr("Contents/section0.xml", section)
            t = layout.decode(layout_file(f).splitlines()[2])
        cell = next(c for c in t["cells"] if (c["r"], c["c"]) == (0, 1))
        self.assertEqual(cell["t"], "데이터 요구사항 (Data)\n둘째 줄")
        self.assertEqual(cell["rn"], [{"t": "데이터 요구사항 ", "sz": 11.0}, {"t": "(Data)\n", "b": 1, "sz": 9.0},
                                      {"t": "둘째 줄"}])   # 모양 정보 없는 글자 = 기본 모양
        self.assertNotIn("rn", next(c for c in t["cells"] if (c["r"], c["c"]) == (0, 0)))

    def test_hwpx_italic_underline(self):
        """HWPX 글자 모양의 기울임·밑줄(BOTTOM) → 'i'·'u' (칸 모양과 부분 모양). 밑줄 NONE·TOP 은 없음으로"""
        import tempfile
        import zipfile
        from pathlib import Path
        from .docs import layout
        from .docs.extract import layout_file
        header = ('<hh:head xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"><hh:refList><hh:charProperties>'
                  '<hh:charPr id="1" height="1000"><hh:underline type="NONE" shape="SOLID"/></hh:charPr>'
                  '<hh:charPr id="2" height="1000"><hh:italic/><hh:underline type="BOTTOM" shape="SOLID"/></hh:charPr>'
                  '<hh:charPr id="3" height="1000"><hh:underline type="TOP" shape="SOLID"/></hh:charPr>'
                  '</hh:charProperties></hh:refList></hh:head>')
        section = HWPX_SECTION.replace(
            "<hp:p><hp:run><hp:t>첫 줄</hp:t></hp:run></hp:p>",
            '<hp:p><hp:run charPrIDRef="1"><hp:t>본 사업은 </hp:t></hp:run>'
            '<hp:run charPrIDRef="2"><hp:t>하도급을 불허함</hp:t></hp:run><hp:run charPrIDRef="3"><hp:t>.</hp:t></hp:run></hp:p>')
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.hwpx"
            with zipfile.ZipFile(f, "w") as z:
                z.writestr("Contents/header.xml", header)
                z.writestr("Contents/section0.xml", section)
            t = layout.decode(layout_file(f).splitlines()[2])
        cell = next(c for c in t["cells"] if (c["r"], c["c"]) == (0, 1))
        self.assertEqual(cell["rn"][:3], [{"t": "본 사업은 ", "sz": 10.0}, {"t": "하도급을 불허함", "i": 1, "u": 1, "sz": 10.0},
                                          {"t": ".\n", "sz": 10.0}])
        self.assertNotIn("u", cell)   # 칸 모양은 첫 글자(밑줄 없음) 기준

    def test_runs_follow_text_edits(self):
        """부분 모양: 자리표시 채우기는 부분마다, 두 부분에 걸친 낱말은 글 차이로 다시 나눔. 옛 이름 바꾸기는 자리로 자름.
        글만 바뀌어 맞지 않으면 무시"""
        from .docs import layout
        cell = {"r": 0, "c": 0, "t": "○ 한국철도공사에서 {사업명}", "rn": [{"t": "○ 한국철도", "b": 1}, {"t": "공사에서 {사업명}", "sz": 9.0}]}
        c = layout.decode(layout.map_text(layout.encode(1, 1, [dict(cell)]),
                                          lambda s: s.replace("한국철도공사", "{발주기관}").replace("{사업명}", "새 사업")))["cells"][0]
        self.assertEqual(c["t"], "○ {발주기관}에서 새 사업")
        self.assertEqual(c["rn"], [{"t": "○ {발주기관}", "b": 1}, {"t": "에서 새 사업", "sz": 9.0}])
        secs = [{"title": "보안", "kind": "keep", "body": layout.encode(1, 1, [dict(cell)])}]
        self.assertTrue(rfpdoc.replace_spot(secs, [0, 0, 0, 2, "한국철도공사"], "우리공사"))
        c = layout.decode(secs[0]["body"])["cells"][0]
        self.assertEqual(c["rn"], [{"t": "○ 우리공사", "b": 1}, {"t": "에서 {사업명}", "sz": 9.0}])
        self.assertIsNone(layout.runs(dict(cell, t="다른 글")))

    def test_docx_runs(self):
        """부분 모양 → Word 글자(run)마다 크기·굵기·자간. 맞지 않으면 칸 모양 하나로"""
        import datetime
        from types import SimpleNamespace
        from docx import Document as Docx
        from . import docx_export
        from .docs import layout

        def render(cell):
            secs = [{"title": "보안", "kind": "common", "body": layout.encode(1, 1, [cell], [300])}]
            data, _ = docx_export.rfp_docx(SimpleNamespace(title="T", meta={}), [], style.DEFAULT, secs,
                                           datetime.date(2026, 1, 1))
            return Docx(io.BytesIO(data)).tables[-1].cell(0, 0)

        cell = {"r": 0, "c": 0, "t": "◦ 착수\n보고", "sz": 10.0, "ls": -0.8,
                "rn": [{"t": "◦", "sz": 10.0, "ls": -0.8}, {"t": " 착수\n보고", "sz": 12.0, "b": 1}]}
        p0, p1 = render(cell).paragraphs
        self.assertEqual([(r.text, r.font.size.pt, r.bold) for r in p0.runs], [("◦", 10.0, None), (" 착수", 12.0, True)])
        self.assertIsNone(p0.runs[1]._r.rPr.find(qn("w:spacing")))            # 첫 글자 자간이 뒤로 번지지 않음
        self.assertEqual([(r.text, r.font.size.pt) for r in p1.runs], [("보고", 12.0)])
        plain = render(dict(cell, t="다른 글")).paragraphs[0].runs
        self.assertEqual([(r.text, r.font.size.pt) for r in plain], [("다른 글", 10.0)])
        # 기울임·밑줄: 칸 모양과 부분 모양 모두. rPr 요소 순서(rFonts, b, i, spacing, sz, u)를 지켜야 Word 가 엶
        cell = {"r": 0, "c": 0, "t": "본 사업은 하도급을 불허함", "i": 1, "ls": -0.5,
                "rn": [{"t": "본 사업은 ", "i": 1}, {"t": "하도급을 불허함", "b": 1, "u": 1, "ls": -0.5}]}
        r0, r1 = render(cell).paragraphs[0].runs
        self.assertEqual([(r.italic, r.underline, r.bold) for r in (r0, r1)], [(True, None, None), (None, True, True)])
        order = [qn(x) for x in ("w:rFonts", "w:b", "w:i", "w:spacing", "w:sz", "w:u")]
        tags = [e.tag for e in r1._r.rPr if e.tag in order]
        self.assertEqual(tags, sorted(tags, key=order.index))
        self.assertIn(qn("w:u"), tags)
        whole = render(dict(cell, t="다른 글")).paragraphs[0].runs[0]   # 부분 모양이 안 맞으면 칸 모양(기울임)
        self.assertEqual((whole.italic, whole.underline), (True, None))

    def test_docx_inner_table(self):
        """칸 안의 표 → Word 칸 안에 표 (앞뒤 글은 문단, 표 뒤에 빈 문단을 하나 더 만들지 않음). 맞지 않으면 줄 글"""
        import datetime
        from types import SimpleNamespace
        from docx import Document as Docx
        from . import docx_export
        from .docs import layout

        def render(cell):
            secs = [{"title": "보안", "kind": "common", "body": layout.encode(1, 1, [cell], [300])}]
            data, _ = docx_export.rfp_docx(SimpleNamespace(title="T", meta={}), [], style.DEFAULT, secs,
                                           datetime.date(2026, 1, 1))
            return Docx(io.BytesIO(data)).tables[-1].cell(0, 0)

        cell = render(self._nested_cell())
        self.assertEqual([x.tag.split("}")[1] for x in cell._tc], ["tcPr", "p", "tbl", "p"])
        self.assertEqual([p.text for p in cell.paragraphs], ["앞 옛공사", "뒤"])
        inner = cell.tables[0]
        self.assertEqual((len(inner.rows), len(inner.columns), inner.cell(1, 1).text), (2, 2, "90"))
        starts = dict(self._nested_cell(), t=self._nested_cell()["t"].split("\n", 1)[1])   # 칸이 표로 시작
        starts["tb"][0]["at"] = 0
        self.assertEqual([x.tag.split("}")[1] for x in render(starts)._tc], ["tcPr", "tbl", "p"])
        broken = dict(self._nested_cell(), t="전혀 다른 글")
        self.assertEqual((render(broken).tables, render(broken).text), ([], "전혀 다른 글"))

    def test_hwpx_header_rows(self):
        """tc@header="1" + tbl@repeatHeader="1" → 'hd'(위에서부터 머리글 행 수). 반복을 끈 표는 없음"""
        from .docs import layout
        marked = HWPX_SECTION.replace('<hp:tbl rowCnt="2" colCnt="2">', '<hp:tbl rowCnt="2" colCnt="2" repeatHeader="1">') \
            .replace("<hp:tc><hp:subList><hp:p><hp:run><hp:t>첫 줄", '<hp:tc header="1"><hp:subList><hp:p><hp:run><hp:t>첫 줄') \
            .replace('<hp:cellSpan colSpan="1" rowSpan="2"/>', '<hp:cellSpan colSpan="1" rowSpan="1"/>')   # 첫 행에 병합 없게
        self.assertEqual(layout.decode(self._hwpx_lines(marked)[2]).get("hd"), 1)
        off = marked.replace('repeatHeader="1"', 'repeatHeader="0"')
        self.assertNotIn("hd", layout.decode(self._hwpx_lines(off)[2]))
        # 첫 행 '구분' 칸이 2행까지 병합 → 1행만 머리글로 하면 병합이 걸침 → 머리글 없음 (Word 가 반복하지 못함)
        cells = [{"r": 0, "c": 0, "rs": 2}, {"r": 0, "c": 1}, {"r": 1, "c": 1}, {"r": 2, "c": 0}, {"r": 2, "c": 1}]
        self.assertEqual(layout.head_rows(cells, {0}), 0)
        self.assertEqual(layout.head_rows(cells, {0, 1}), 2)
        self.assertEqual(layout.head_rows(cells, {1}), 0)   # 맨 위 행부터가 아니면 반복 안 함

    def test_docx_header_rows_repeat(self):
        """'hd' → 위 행들의 w:trPr 에 w:tblHeader (w:trHeight 뒤: 순서가 틀리면 Word 가 못 엶)"""
        import datetime
        from types import SimpleNamespace
        from docx import Document as Docx
        from docx.oxml.ns import qn
        from . import docx_export
        from .docs import layout
        cells = [{"r": r, "c": c, "rs": 1, "cs": 1, "t": f"{r}{c}"} for r in range(4) for c in range(2)]
        tbl = layout.encode(4, 2, cells, [100, 100], [20, 20, 20, 20], None, 2)
        draft = SimpleNamespace(title="T", meta={})
        secs = [{"title": "보안", "kind": "common", "body": tbl}]
        data, _ = docx_export.rfp_docx(draft, [], style.DEFAULT, secs, datetime.date(2026, 1, 1))
        t = Docx(io.BytesIO(data)).tables[-1]
        trprs = [row._tr.trPr for row in t.rows]
        self.assertEqual([p.find(qn("w:tblHeader")) is not None for p in trprs], [True, True, False, False])
        self.assertEqual([x.tag.split("}")[1] for x in trprs[0]], ["trHeight", "tblHeader"])
        self.assertNotIn("hd", layout.decode(layout.encode(2, 1, cells[:2], head=2)))   # 모든 행이 머리글이면 넣지 않음

    def test_hwpx_caption_kept(self):
        """표 캡션('< 추 진 일 정 >')이 사라지지 않음: 위쪽 캡션은 표 앞 줄, 아래쪽은 표 뒤 줄"""
        cap = lambda side: (f'<hp:caption side="{side}"><hp:subList><hp:p><hp:run><hp:t>&lt; 추 진 일 정 &gt;</hp:t>'
                            '</hp:run></hp:p></hp:subList></hp:caption>')
        for side, want in (("TOP", ["표 앞 문단", "< 추 진 일 정 >", "[[표]]", "표 뒤 문단"]),
                           ("BOTTOM", ["표 앞 문단", "[[표]]", "< 추 진 일 정 >", "표 뒤 문단"])):
            lines = self._hwpx_lines(HWPX_SECTION.replace('<hp:tbl rowCnt="2" colCnt="2">',
                                                          '<hp:tbl rowCnt="2" colCnt="2">' + cap(side)))
            self.assertEqual([x[:5] if x.startswith("[[표]]") else x for x in lines[1:]], want, side)

    def test_hwpx_table_order_in_paragraph(self):
        """한 문단에 표와 글이 같이 있을 때 화면 차례대로 (실제 HWPX 의 lineseg 위치로 확인한 규칙).
        글자처럼 취급하는 표 → 표 뒤 글은 표 다음 줄. 떠 있는 표 → 문단 글 다음. 글 없는 글자 취급 표 → 줄을 나누지 않음"""
        from .docs import layout
        tbl = lambda pos, t="칸": (f'<hp:tbl rowCnt="1" colCnt="1">{pos}<hp:tr><hp:tc><hp:subList><hp:p><hp:run><hp:t>{t}</hp:t>'
                                  '</hp:run></hp:p></hp:subList><hp:cellAddr colAddr="0" rowAddr="0"/></hp:tc></hp:tr></hp:tbl>')
        inline, floating = '<hp:pos treatAsChar="1"/>', '<hp:pos treatAsChar="0" vertOffset="2449"/>'
        para = lambda t: f'<hp:p><hp:run><hp:t>앞</hp:t>{t}<hp:t>뒤 제목</hp:t></hp:run></hp:p>'
        sec = lambda body: HWPX_SECTION.replace("<hp:p><hp:run><hp:t>표 뒤 문단</hp:t></hp:run></hp:p>", body)
        short = lambda lines: [x[:5] if x.startswith("[[표]]") else x for x in lines[3:]]
        self.assertEqual(short(self._hwpx_lines(sec(para(tbl(inline))))), ["앞", "[[표]]", "뒤 제목"])
        self.assertEqual(short(self._hwpx_lines(sec(para(tbl(floating))))), ["앞뒤 제목", "[[표]]"])
        self.assertEqual(short(self._hwpx_lines(sec(para(tbl(inline, ""))))), ["앞뒤 제목", "[[표]]"])
        # 칸 안: 안쪽 표 뒤 글이 안쪽 표 다음 줄, 'tb' 위치도 맞음
        lines = self._hwpx_lines(HWPX_SECTION.replace("<hp:t>첫 줄</hp:t>", f"<hp:t>첫 줄</hp:t>{tbl(inline, '안')}<hp:t>표 제목</hp:t>"))
        cell = next(c for c in layout.decode(lines[2])["cells"] if (c["r"], c["c"]) == (0, 1))
        self.assertEqual(cell["t"], "첫 줄\n안\n표 제목\n둘째 줄")
        (e,) = layout.inner_tables(cell)
        self.assertEqual(e["at"], 1)

    def test_hwpx_all_sections(self):
        """구역(section) 파일이 여럿이면 번호 차례대로 모두 (section10 이 section2 뒤)"""
        import tempfile
        import zipfile
        from pathlib import Path
        from .docs.extract import hwpx_to_text, layout_file
        one = lambda t: HWPX_SECTION.split("<hp:p>")[0] + f"<hp:p><hp:run><hp:t>{t}</hp:t></hp:run></hp:p></hs:sec>"
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.hwpx"
            with zipfile.ZipFile(f, "w") as z:
                for n in (10, 0, 2, 1):
                    z.writestr(f"Contents/section{n}.xml", HWPX_SECTION if n == 1 else one(f"구역 {n}"))
            lines = layout_file(f).splitlines()
            text = hwpx_to_text(f)
        self.assertEqual([x for x in lines if x.startswith("구역")], ["구역 0", "구역 2", "구역 10"])
        self.assertEqual(lines.index("구역 0"), 0)
        self.assertTrue(lines[3].startswith("[[표]]") and lines[-1] == "구역 10")
        self.assertLess(text.index("구역 2"), text.index("구역 10"))

    def test_docx_merged_table(self):
        import datetime
        from types import SimpleNamespace
        from docx import Document as Docx
        from . import docx_export
        from .docs import layout
        tbl = layout.encode(2, 2, [{"r": 0, "c": 0, "rs": 2, "cs": 1, "t": "구분"}, {"r": 0, "c": 1, "t": "가"},
                                   {"r": 1, "c": 1, "t": "{발주기관} 나"}], [100, 300])
        draft = SimpleNamespace(title="T", meta={"org": "우리공사"})
        secs = [{"title": "보안", "kind": "common", "body": "앞\n" + tbl + "\n뒤"}]
        data, _ = docx_export.rfp_docx(draft, [], style.DEFAULT, secs, datetime.date(2026, 1, 1))
        doc = Docx(io.BytesIO(data))
        t = doc.tables[-1]
        self.assertEqual(len(t.rows), 2)
        self.assertEqual(t.cell(0, 0)._tc, t.cell(1, 0)._tc)       # 세로 병합
        self.assertEqual(t.cell(1, 1).text, "우리공사 나")         # 칸 안 자리표시도 채움
        self.assertEqual([round(c.width.pt) for c in t.columns], [100, 300])   # 원본 열 너비

    def test_hwpx_cell_look(self):
        """header.xml 의 칸 모양(선·배경)·글자 모양(색·굵기)이 칸으로"""
        import tempfile
        import zipfile
        from pathlib import Path
        from .docs import layout
        from .docs.extract import layout_file
        header = """<?xml version="1.0" encoding="UTF-8"?>
<hh:head xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head" xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core"><hh:refList>
 <hh:borderFills>
  <hh:borderFill id="3"><hh:leftBorder type="NONE" width="0.1 mm" color="#000000"/><hh:rightBorder type="SOLID" width="0.12 mm" color="#000000"/>
   <hh:topBorder type="DOT" width="0.12 mm" color="#999999"/><hh:bottomBorder type="SOLID" width="0.5 mm" color="#000000"/>
   <hc:fillBrush><hc:winBrush faceColor="#000080" hatchColor="#000000" alpha="0"/></hc:fillBrush></hh:borderFill>
  <hh:borderFill id="4"><hh:leftBorder type="SOLID" width="0.12 mm" color="#000000"/><hh:rightBorder type="SOLID" width="0.12 mm" color="#000000"/>
   <hh:topBorder type="SOLID" width="0.12 mm" color="#000000"/><hh:bottomBorder type="SOLID" width="0.12 mm" color="#000000"/></hh:borderFill>
 </hh:borderFills>
 <hh:charProperties><hh:charPr id="7" height="1000" textColor="#FFFFFF"><hh:bold/></hh:charPr><hh:charPr id="0" textColor="#000000"/></hh:charProperties>
</hh:refList></hh:head>"""
        section = HWPX_SECTION.replace("<hp:tc><hp:subList><hp:p><hp:run><hp:t>구분",
                                       '<hp:tc borderFillIDRef="3"><hp:subList><hp:p><hp:run charPrIDRef="7"><hp:t>구분', 1)
        section = section.replace("<hp:tc><hp:subList><hp:p><hp:run><hp:t>첫 줄",
                                  '<hp:tc borderFillIDRef="4"><hp:subList><hp:p><hp:run charPrIDRef="0"><hp:t>첫 줄', 1)
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.hwpx"
            with zipfile.ZipFile(f, "w") as z:
                z.writestr("Contents/header.xml", header)
                z.writestr("Contents/section0.xml", section)
            t = layout.decode(layout_file(f).splitlines()[2])
        head = next(c for c in t["cells"] if c["t"] == "구분")
        self.assertEqual(head["bg"], "000080")
        self.assertEqual((head["fg"], head["b"]), ("FFFFFF", 1))
        self.assertEqual(head["bd"], [None, ["dotted", 0.5, "999999"], ["single", 0.5, "000000"], ["single", 1.42, "000000"]])
        plain = next(c for c in t["cells"] if c["t"].startswith("첫 줄"))
        self.assertFalse({"bg", "bd", "fg", "b"} & set(plain))   # 보통 가는 검은 선·검은 글 → 따로 적지 않음

    def test_hwpx_align_size_height(self):
        """문단 정렬(paraPr)·칸 세로 정렬(subList)·글자 크기(charPr height)·칸 높이(cellSz) → al·va·sz·h"""
        import tempfile
        import zipfile
        from pathlib import Path
        from .docs import layout
        from .docs.extract import layout_file
        header = """<?xml version="1.0" encoding="UTF-8"?>
<hh:head xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"><hh:refList>
 <hh:charProperties><hh:charPr id="5" height="1200"/></hh:charProperties>
 <hh:paraProperties><hh:paraPr id="2"><hh:align horizontal="CENTER" vertical="BASELINE"/></hh:paraPr>
  <hh:paraPr id="3"><hh:align horizontal="JUSTIFY" vertical="BASELINE"/></hh:paraPr></hh:paraProperties>
</hh:refList></hh:head>"""
        section = HWPX_SECTION.replace('<hp:tc><hp:subList><hp:p><hp:run><hp:t>구분',
                                       '<hp:tc><hp:subList vertAlign="CENTER"><hp:p paraPrIDRef="2"><hp:run charPrIDRef="5"><hp:t>구분', 1)
        section = section.replace('<hp:tc><hp:subList><hp:p><hp:run><hp:t>첫 줄',
                                  '<hp:tc><hp:subList vertAlign="TOP"><hp:p paraPrIDRef="3"><hp:run><hp:t>첫 줄', 1)
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.hwpx"
            with zipfile.ZipFile(f, "w") as z:
                z.writestr("Contents/header.xml", header)
                z.writestr("Contents/section0.xml", section)
            t = layout.decode(layout_file(f).splitlines()[2])
        head = next(c for c in t["cells"] if c["t"] == "구분")
        self.assertEqual((head["al"], head["va"], head["sz"]), ("c", "c", 12.0))
        plain = next(c for c in t["cells"] if c["t"].startswith("첫 줄"))
        self.assertFalse({"al", "va", "sz", "hh"} & set(plain))   # 양쪽·위 정렬은 Word 기본, 임시 키는 버림
        self.assertEqual(t["h"], [10.0, 0])   # 병합 안 한 칸 높이(1000 HWPUNIT)만, 모르는 행은 0

    def test_viewer_align_size_height(self):
        from pipeline.rfp_template.build.xhtml_layout import convert
        html = ('<table><tr style="height:30.5pt"><td style="vertical-align:middle">'
                '<p style="text-align:center; font-size:12pt"><span style="font-size:11pt">가</span></p></td>'
                '<td style="vertical-align:top"><p style="text-align:justify"><span>나</span></p></td></tr></table>')
        t = convert([html])["tables"][0]
        self.assertEqual(t["h"], [30.5])
        a, b = t["cells"]
        self.assertEqual((a["va"], a["al"], a["sz"]), ("c", "c", 11.0))   # 글자 크기는 span 이 먼저
        self.assertFalse({"va", "al", "sz"} & set(b))

    def test_docx_align_size_height(self):
        """al·va·sz·h → Word 문단 정렬·칸 세로 정렬·글자 크기·행 최소 높이. 쪽보다 넓은 표는 글자·높이도 같은 비율로"""
        from docx import Document as Docx
        from docx.enum.table import WD_ALIGN_VERTICAL, WD_ROW_HEIGHT_RULE
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Pt
        from . import docx_export
        from .docs import layout
        cells = [{"r": 0, "c": 0, "t": "가운데", "al": "c", "va": "c", "sz": 12}, {"r": 0, "c": 1, "t": "오른쪽", "al": "r", "va": "b"},
                 {"r": 1, "c": 0, "t": "보통"}, {"r": 1, "c": 1, "t": "작게", "sz": 6}]
        for widths, scale in (([100, 200], 1.0), ([482, 482], 0.5)):   # 쪽 너비(482pt)의 두 배 → 절반으로
            doc = docx_export.new_document()
            docx_export._table(doc, layout.decode(layout.encode(2, 2, cells, widths, [40, 0])))
            buf = io.BytesIO()
            doc.save(buf)
            tbl = Docx(io.BytesIO(buf.getvalue())).tables[0]
            mid, right = tbl.cell(0, 0), tbl.cell(0, 1)
            self.assertEqual(mid.paragraphs[0].alignment, WD_ALIGN_PARAGRAPH.CENTER)
            self.assertEqual(mid.vertical_alignment, WD_ALIGN_VERTICAL.CENTER)
            self.assertEqual(right.paragraphs[0].alignment, WD_ALIGN_PARAGRAPH.RIGHT)
            self.assertEqual(right.vertical_alignment, WD_ALIGN_VERTICAL.BOTTOM)
            self.assertIsNone(tbl.cell(1, 0).paragraphs[0].alignment)
            self.assertEqual(mid.paragraphs[0].runs[0].font.size, Pt(max(7, 12 * scale)))
            self.assertEqual(tbl.cell(1, 0).paragraphs[0].runs[0].font.size, Pt(9))   # 모르면 9pt
            self.assertEqual(tbl.cell(1, 1).paragraphs[0].runs[0].font.size, Pt(7))   # 7pt 아래로는 안 줄임
            self.assertEqual((tbl.rows[0].height, tbl.rows[0].height_rule), (Pt(40 * scale), WD_ROW_HEIGHT_RULE.AT_LEAST))
            self.assertIsNone(tbl.rows[1].height)

    def test_hwpx_spacing_and_margins(self):
        """charPr 자간(글자 크기의 %) → ls(pt), 표 inMargin → 표 pd, hasMargin=1 인 칸만 칸 pd"""
        import tempfile
        import zipfile
        from pathlib import Path
        from .docs import layout
        from .docs.extract import _size, layout_file
        self.assertEqual(_size(1200, -5), {"sz": 12.0, "ls": -0.6})
        self.assertEqual(_size(1200, 0), {"sz": 12.0})
        header = """<?xml version="1.0" encoding="UTF-8"?>
<hh:head xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"><hh:refList><hh:charProperties>
 <hh:charPr id="5" height="1000"><hh:spacing hangul="-10" latin="0"/></hh:charPr></hh:charProperties></hh:refList></hh:head>"""
        section = HWPX_SECTION.replace('<hp:tbl rowCnt="2" colCnt="2">',
                                       '<hp:tbl rowCnt="2" colCnt="2"><hp:inMargin left="141" right="141" top="0" bottom="0"/>', 1)
        section = section.replace('<hp:tc><hp:subList><hp:p><hp:run><hp:t>구분',
                                  '<hp:tc hasMargin="1"><hp:subList><hp:p><hp:run charPrIDRef="5"><hp:t>구분', 1)
        section = section.replace('<hp:cellAddr colAddr="0" rowAddr="0"/>',
                                  '<hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellMargin left="510" right="510" top="141" bottom="141"/>', 1)
        section = section.replace('<hp:tc><hp:subList><hp:p><hp:run><hp:t>첫 줄',
                                  '<hp:tc hasMargin="0"><hp:subList><hp:p><hp:run><hp:t>첫 줄', 1)
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.hwpx"
            with zipfile.ZipFile(f, "w") as z:
                z.writestr("Contents/header.xml", header)
                z.writestr("Contents/section0.xml", section)
            t = layout.decode(layout_file(f).splitlines()[2])
        self.assertEqual(t["pd"], [1.41, 1.41, 0.0, 0.0])
        head = next(c for c in t["cells"] if c["t"] == "구분")
        self.assertEqual((head["ls"], head["pd"]), (-1.0, [5.1, 5.1, 1.41, 1.41]))
        plain = next(c for c in t["cells"] if c["t"].startswith("첫 줄"))
        self.assertFalse({"ls", "pd"} & set(plain))

    def test_docx_spacing_and_margins(self):
        """ls → w:spacing(1/20pt, rPr 안 sz 앞), 표 pd → w:tblCellMar(tblPr 안 tblLook 앞), 칸 pd → w:tcMar"""
        import re
        import zipfile
        from docx import Document as Docx
        from . import docx_export
        from .docs import layout
        cells = [{"r": 0, "c": 0, "t": "좁게", "ls": -1.2, "fg": "FF0000", "pd": [5.1, 5.1, 1.41, 1.41]}, {"r": 0, "c": 1, "t": "보통"}]
        doc = docx_export.new_document()
        docx_export._table(doc, layout.decode(layout.encode(1, 2, cells, [100, 200], None, [1.41, 1.41, 0, 0])))
        buf = io.BytesIO()
        doc.save(buf)
        x = zipfile.ZipFile(buf).read("word/document.xml").decode()
        self.assertRegex(x, r'<w:color w:val="FF0000"/><w:spacing w:val="-24"/>.*?<w:sz ')
        self.assertEqual(x.count("<w:spacing w:val="), 1)   # 자간 없는 칸은 기본 (문단 간격 w:spacing 은 w:after 등)
        mar = re.search(r"<w:tblCellMar>(.*?)</w:tblCellMar>", x).group(1)
        self.assertEqual(re.findall(r'<w:(\w+) w:w="(\d+)"', mar), [("top", "0"), ("left", "28"), ("bottom", "0"), ("right", "28")])
        self.assertRegex(x, r"</w:tblCellMar><w:tblLook ")
        self.assertRegex(x, r'<w:tcMar><w:top w:w="28" w:type="dxa"/><w:left w:w="102" w:type="dxa"/>')
        Docx(io.BytesIO(buf.getvalue()))   # 다시 열림

    def test_hwp_colors(self):
        from .docs.extract import _bgr, _look
        self.assertEqual(_bgr(0x00EFCDC0), "C0CDEF")   # COLORREF 는 BGR 순서
        self.assertEqual(_look([("single", 0.12, "000000")] * 4, None), {})
        self.assertEqual(_look([(None, 0.1, "000000")] * 4, "F2F2F2"), {"bd": [None] * 4, "bg": "F2F2F2"})

    def test_new_document_without_default_docx(self):
        """보안 프로그램이 python-docx 의 default.docx 를 지워도(2026-12-10 실제로 지워짐) 백업으로 되살려 Word 를 만듦.
        되살릴 수 없으면 백업을 바로, 백업도 없으면 풀어 둔 서식 폴더"""
        import shutil
        import tempfile
        from pathlib import Path
        from unittest import mock

        import docx
        from pipeline import docx_export
        backup = docx_export.BLANK_BACKUP
        self.assertTrue(backup.exists(), "저장소에 default.docx 백업이 있어야 함")

        def save(doc):
            doc.add_paragraph("본문")
            buf = io.BytesIO()
            doc.save(buf)
            self.assertGreater(len(buf.getvalue()), 1000)

        real_folder = Path(docx.__file__).parent / "templates" / "default-docx-template"
        with tempfile.TemporaryDirectory() as tmp:
            templates = Path(tmp, "docx", "templates")
            templates.mkdir(parents=True)
            with mock.patch.object(docx, "__file__", str(Path(tmp, "docx", "__init__.py"))):
                # 1) 백업으로 되살림
                self.assertIsNone(docx_export._blank_template())
                self.assertEqual((templates / "default.docx").read_bytes(), backup.read_bytes())
                # 2) 되살릴 수 없으면 백업 파일을 바로 엶 (확장자가 .bak 이어도)
                (templates / "default.docx").unlink()
                with mock.patch("shutil.copyfile", side_effect=PermissionError):
                    path = docx_export._blank_template()
                self.assertEqual(path, str(backup))
                save(docx_export.Document(path))
                # 3) 백업도 없으면 풀어 둔 서식 폴더
                with mock.patch.object(docx_export, "BLANK_BACKUP", Path(tmp, "없음.bak")):
                    shutil.copytree(real_folder, templates / "default-docx-template")
                    path = docx_export._blank_template()
                self.assertEqual(path, str(templates / "default-docx-template"))
                save(docx_export.Document(path))

    def test_docx_cell_look(self):
        """칸 배경·선·글자 색이 Word 칸 서식으로 (요소 순서도 스키마대로)"""
        import re
        import zipfile
        from docx import Document as Docx
        from . import docx_export
        from .docs import layout
        doc = docx_export.new_document()
        cells = [{"r": 0, "c": 0, "rs": 2, "cs": 1, "t": "머리", "bg": "000080", "fg": "FFFFFF", "b": 1,
                  "bd": [None, ["dotted", 0.5, "999999"], ["single", 0.5, "000000"], ["double", 1.5, "000000"]]},
                 {"r": 0, "c": 1, "t": "보통"}, {"r": 1, "c": 1, "t": "아래"}]
        docx_export._table(doc, layout.decode(layout.encode(2, 2, cells, [100, 200])))
        buf = io.BytesIO()
        doc.save(buf)
        x = zipfile.ZipFile(buf).read("word/document.xml").decode()
        self.assertEqual(x.count('w:fill="000080"'), 2)    # 세로 병합한 두 행 모두
        borders = re.search(r"<w:tcBorders>(.*?)</w:tcBorders>", x).group(1)
        self.assertEqual(re.findall(r"<w:(\w+) ", borders), ["top", "left", "bottom", "right"])
        self.assertIn('<w:left w:val="nil"/>', borders)
        self.assertIn('<w:top w:val="dotted" w:sz="4" w:space="0" w:color="999999"/>', borders)
        self.assertIn('<w:bottom w:val="double" w:sz="12"', borders)
        self.assertRegex(x, r"<w:tcBorders>.*?</w:tcBorders><w:shd ")
        run = Docx(io.BytesIO(buf.getvalue())).tables[0].cell(0, 0).paragraphs[0].runs[0]
        self.assertTrue(run.font.bold)
        self.assertEqual(str(run.font.color.rgb), "FFFFFF")
        self.assertNotIn("tcBorders", x.split("보통")[0].rsplit("<w:tc>", 1)[-1])   # 정보 없는 칸은 표 기본선

    def test_grid_drops_stray_caption_outside_declared_size(self):
        """HWP 표 캡션이 엉뚱한 위치의 칸으로 읽혀도 표가 수십억 칸으로 늘지 않음 (Word 내려받기가 멈추던 문제)"""
        from .docs import layout
        cells = [{"r": 0, "c": 0, "rs": 1, "cs": 1, "t": "구분"}, {"r": 0, "c": 1, "rs": 1, "cs": 3, "t": "넘침"},
                 {"r": 54644, "c": 45730, "rs": 1, "cs": 8504, "t": "(단위 : 천원)"}]
        nr, nc, out = layout.grid(cells, 1, 2)
        self.assertEqual((nr, nc), (1, 2))
        self.assertEqual([c["t"] for c in out], ["구분", "넘침"])
        self.assertEqual(out[1]["cs"], 1)
        self.assertEqual(layout.grid(cells[:2])[:2], (1, 4))   # 크기를 모르면 칸에 맞춤

    def test_oversized_saved_table_becomes_text_not_hang(self):
        from docx import Document as Docx
        from . import docx_export
        doc = docx_export.new_document()
        docx_export._table(doc, {"nr": 54645, "nc": 54234, "cells": [{"r": 0, "c": 0, "rs": 1, "cs": 1, "t": "가"},
                                                                    {"r": 0, "c": 1, "rs": 1, "cs": 1, "t": "나"}]})
        self.assertEqual(len(doc.tables), 0)
        self.assertIn("가 | 나", doc.paragraphs[-1].text)

    def test_standard_template_has_real_tables(self):
        from .docs import layout
        bodies = [s["body"] for s in rfpdoc.standard() if s["kind"] == "common"]
        tables = [layout.decode(x) for b in bodies for x in b.splitlines() if x.startswith(layout.PREFIX)]
        self.assertGreater(len(tables), 20)
        self.assertTrue(any(c["rs"] > 1 or c["cs"] > 1 for t in tables for c in t["cells"]))   # 병합 칸이 있음
        looks = [c for t in tables for c in t["cells"]]
        self.assertTrue(any(c.get("bg") for c in looks))                                         # 원본 칸 배경색
        self.assertTrue(any(b and b[0] in ("dotted", "dashed") for c in looks for b in c.get("bd") or []))   # 원본 점선
        self.assertTrue(any(b and b[0] == "double" for c in looks for b in c.get("bd") or []))   # 원본 이중선


class RebuildLayoutTests(TestCase):
    """rebuild_layouts: 원본이 남은 HWP·HWPX 문서의 표 모양 글을 다시 만들고 텍스트/ 의 .layout 파일도 갱신"""

    def setUp(self):
        import tempfile
        import zipfile
        from pathlib import Path
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(override_settings(BASE_DIR=self.tmp))
        (self.tmp / "원본").mkdir()
        (self.tmp / "텍스트").mkdir()
        with zipfile.ZipFile(self.tmp / "원본" / "a.hwpx", "w") as z:
            z.writestr("Contents/section0.xml", HWPX_SECTION)
        n = Notice.objects.create(source=Source.MANUAL, notice_no="N1", title="t")
        mk = lambda name, path, **kw: Document.objects.create(notice=n, file_name=name, path=path,
                                                            text_path=f"텍스트/{name.rsplit('.', 1)[0]}.txt", **kw)
        self.has_orig = mk("a.hwpx", "원본/a.hwpx")
        self.old = mk("b.hwpx", "원본/a.hwpx", layout="옛 표 모양")        # 서식 추가 전에 만든 것
        self.gone = mk("c.hwp", "원본/c.hwp")                              # 원본이 지워짐
        self.gone_file = mk("d.hwp", "원본/d.hwp")                         # 원본은 없고 .layout 파일만
        (self.tmp / "텍스트" / "d.layout").write_text("파일의 표 모양", encoding="utf-8")
        self.pdf = mk("e.pdf", "원본/e.pdf")

    def run_cmd(self, *args):
        from io import StringIO
        from django.core.management import call_command
        out = StringIO()
        call_command("rebuild_layouts", *args, stdout=out)
        return out.getvalue()

    def test_rebuild_missing_only(self):
        out = self.run_cmd()
        self.assertIn("HWP·HWPX·PDF 5건: 갱신 1 · 파일에서 1 · 있음 1 · 원본 없음 2", out)   # e.pdf 도 원본 없음
        self.has_orig.refresh_from_db()
        self.assertIn("[[표]]", self.has_orig.layout)
        self.assertEqual((self.tmp / "텍스트" / "a.layout").read_text(encoding="utf-8"), self.has_orig.layout)
        self.old.refresh_from_db()
        self.assertEqual(self.old.layout, "옛 표 모양")
        self.gone_file.refresh_from_db()
        self.assertEqual(self.gone_file.layout, "파일의 표 모양")
        self.assertIn("HWP·HWPX·PDF 5건: 있음 3 · 원본 없음 2", self.run_cmd())   # 두 번째는 할 일 없음

    def test_force_and_dry_run(self):
        out = self.run_cmd("--force", "--dry-run")
        self.assertIn("(저장 안 함)", out)
        self.assertIn("갱신 2", out)
        self.old.refresh_from_db()
        self.assertEqual(self.old.layout, "옛 표 모양")
        self.assertFalse((self.tmp / "텍스트" / "b.layout").exists())
        self.run_cmd("--force", "--id", str(self.old.id))
        self.old.refresh_from_db()
        self.assertIn("[[표]]", self.old.layout)
        self.assertTrue((self.tmp / "텍스트" / "b.layout").exists())
        self.assertIn("같음 1", self.run_cmd("--force", "--id", str(self.old.id)))

    def test_extract_text_writes_layout_file(self):
        from io import StringIO
        from django.core.management import call_command
        call_command("extract_text", str(self.tmp / "원본"), str(self.tmp / "out"), stdout=StringIO())
        self.assertTrue((self.tmp / "out" / "a.txt").exists())
        self.assertIn("[[표]]", (self.tmp / "out" / "a.layout").read_text(encoding="utf-8"))


def make_pdf(pages: list[list[str]]) -> bytes:
    """시험용 아주 작은 PDF (A4, Helvetica). pages = 쪽마다 그리기 명령 목록.
    ('line', x0, y0, x1, y1) 선 / ('text', x, y, 글) 글자 / ('bold', x, y, 글) 굵은 글자(Helvetica-Bold) /
    ('italic', x, y, 글) 글자 행렬을 기울인 글자(한글 PDF 의 기울임) / 글자 뒤에 자간 pt 를 더 줄 수 있음 ('text', x, y, 글, -0.5) /
    ('fill', x0, y0, x1, y1, 회색 0~1) 칠한 사각형. 좌표는 PDF 식(왼쪽 아래가 0).
    선 뒤에 굵기·점선 무늬('[3 2] 0')·선 회색(1 = 흰색)을 더 줄 수 있음: ('line', x0, y0, x1, y1, 1.5, '[3 2] 0', 1)"""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>"]
    kids = []
    for cmds in pages:
        ops = []
        for c in cmds:
            if c[0] == "line" and len(c) > 5:
                w, dash, gray = (list(c[5:]) + [0.5, None, 0][len(c) - 5:])[:3]
                ops.append(f"{gray} G {dash or '[] 0'} d {w} w {c[1]} {c[2]} m {c[3]} {c[4]} l S 0 G [] 0 d")
            elif c[0] == "line":
                ops.append(f"0.5 w {c[1]} {c[2]} m {c[3]} {c[4]} l S")
            elif c[0] == "fill":
                ops.append(f"{c[5]} g {c[1]} {c[2]} {c[3] - c[1]} {c[4] - c[2]} re f 0 g")
            elif c[0] == "italic":
                ops.append(f"BT /F1 10 Tf 1 0 0.33 1 {c[1]} {c[2]} Tm ({c[3]}) Tj ET")
            else:
                tc = f"{c[4]} Tc " if len(c) > 4 else ""
                ops.append(f"BT /{'F2' if c[0] == 'bold' else 'F1'} 10 Tf {tc}{c[1]} {c[2]} Td ({c[3]}) Tj ET"
                           + (" BT 0 Tc ET" if tc else ""))   # 자간은 그래픽 상태라 다음 글에 남음 → 되돌림
        stream = "\n".join(ops)
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {len(objs)} 0 R "
                    "/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>")
        kids.append(len(objs))
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>"
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offs).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def open_table(top: float, rows: list[tuple[str, str]], x0=100, mid=200, x1=500, h=20, head=None) -> list[tuple]:
    """바깥 왼쪽·오른쪽 선이 없는 표 (가로줄 + 가운데 세로선 하나). top = 맨 윗선 y.
    head = 회색이면 첫 행을 그 색으로 칠하고 굵은 글자로 (머리글 모양)"""
    cmds = [("fill", x0, top - h, x1, top, head)] if head is not None else []
    cmds += [("line", x0, top - h * i, x1, top - h * i) for i in range(len(rows) + 1)]
    cmds.append(("line", mid, top, mid, top - h * len(rows)))
    for i, (a, b) in enumerate(rows):
        y = top - h * i - 14
        kind = "bold" if head is not None and i == 0 else "text"
        cmds += [(kind, x0 + 5, y, a), (kind, mid + 5, y, b)]
    return cmds


class PdfLayoutTests(SimpleTestCase):
    """PDF → 표 모양 글 (docs/pdf_layout.py). 실제 PDF(공공기관 문서)는 저장소에 넣지 않아 작은 PDF 를 만들어 씀"""

    def layout(self, pages) -> list[str]:
        import tempfile
        from pathlib import Path
        from .docs.extract import layout_file
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.pdf"
            f.write_bytes(make_pdf(pages))
            return layout_file(f).splitlines()

    def cells(self, line) -> list[tuple]:
        from .docs import layout
        t = layout.decode(line)
        return [(c["r"], c["c"], c["rs"], c["cs"], c["t"]) for c in sorted(t["cells"], key=lambda c: (c["r"], c["c"]))]

    def test_grid_merges(self):
        from .docs.pdf_layout import grid
        boxes = [(0, 0, 100, 10), (100, 0, 300, 10),              # 1행: 칸 2개
                 (0, 10, 100, 30), (100, 10, 200, 20), (200, 10, 300, 20),   # 왼쪽 칸이 2행에 걸침
                 (100, 20, 300, 30)]                               # 3행 오른쪽: 2열에 걸침
        nr, nc, cells, xs, ys = grid(boxes)
        self.assertEqual((nr, nc, xs, ys), (3, 3, [0, 100, 200, 300], [0, 10, 20, 30]))
        got = {(c["r"], c["c"], c["rs"], c["cs"]) for c in cells}
        self.assertEqual(got, {(0, 0, 1, 1), (0, 1, 1, 2), (1, 0, 2, 1), (1, 1, 1, 1), (1, 2, 1, 1), (2, 1, 1, 2)})

    def test_open_table_order_footer_bold(self):
        """바깥 세로선 없는 표도 첫 열·끝 열까지 칸으로, 표 앞뒤 글은 제자리, 쪽 번호는 빠짐,
        굵게 하려고 조금씩 비켜 여러 번 찍은 글자는 하나만"""
        page = ([("text", 100, 780, "Before table")]
                + open_table(700, [("Name", "Value"), ("A", "1"), ("B", "2")])
                + [("text", 100, 600, "After table"), ("text", 290, 30, "- 1 -")]
                # 입체 제목: 그림자를 0.12pt 씩 12번 비켜 찍고 마지막에 본 글자를 처음 자리에 (실제 한글 PDF.
                # pdfplumber dedupe_chars 로는 'BBoolldd' 가 남음)
                + [("text", round(100 + 0.12 * i, 2), round(580 - 0.12 * i, 2), "Bold") for i in range(12)]
                + [("text", 100, 580, "Bold")])
        lines = self.layout([page])
        self.assertEqual(lines[0], "Before table")
        self.assertTrue(lines[1].startswith("[[표]]"))
        self.assertEqual(self.cells(lines[1]), [(0, 0, 1, 1, "Name"), (0, 1, 1, 1, "Value"), (1, 0, 1, 1, "A"),
                                                (1, 1, 1, 1, "1"), (2, 0, 1, 1, "B"), (2, 1, 1, 1, "2")])
        self.assertEqual(lines[2:], ["After table", "Bold"])

    def test_dedupe_shadow_chain(self):
        """입체 제목(실제 문서 42 의 좌표): 0.12pt 씩 비켜 찍은 그림자 12개 + 본 글자 → 하나. 떨어진 같은 글자는 남김"""
        from .docs.pdf_layout import _dedupe

        class Page:
            def __init__(self, chars):
                self.chars = chars

            def filter(self, keep):
                return Page([c for c in self.chars if keep(c)])

        chain = [{"text": "제", "size": 16.0, "x0": 105.0 + 0.12 * i, "top": 585.17 + 0.12 * i} for i in range(12)]
        chars = chain + [{"text": "제", "size": 16.0, "x0": 105.0, "top": 585.17},
                         {"text": "제", "size": 16.0, "x0": 140.0, "top": 585.17}]   # 같은 줄의 다른 '제'
        self.assertEqual([c["x0"] for c in _dedupe(Page(chars)).chars], [105.0, 140.0])

    def test_heavy_page_and_time_limit_lines_only(self):
        """내용 스트림이 큰 쪽(선 조각 수만 개 그림)과 시간 상한을 넘긴 뒤의 쪽은 표를 찾지 않고 pypdf 글 줄만.
        글은 남고 빈 글이 아님(저장돼 다시 만들지 않음). 쪽 번호는 빠짐. 가벼운 쪽은 그대로 표"""
        from unittest import mock
        from .docs import pdf_layout
        heavy = ([("text", 100, 780, "Heavy page")] + open_table(700, [("Name", "Value"), ("A", "1")])
                 + [("text", 290, 30, "- 2 -")])
        light = [("text", 100, 780, "Light page")] + open_table(700, [("Key", "Val"), ("B", "2")])
        real = pdf_layout._stream_bytes
        with mock.patch.object(pdf_layout, "_stream_bytes",
                               side_effect=lambda pg: 10 ** 7 if b"Heavy" in pg.get_contents().get_data() else real(pg)):
            lines = self.layout([heavy, light])
        self.assertEqual(lines[0], "Heavy page")
        self.assertFalse(any(x.startswith("[[표]]") for x in lines[:4]), lines)
        for w in ("Name", "Value", "A", "1"):
            self.assertTrue(any(w in x for x in lines[:4]), (w, lines))
        self.assertNotIn("- 2 -", lines)
        self.assertEqual(lines[-2], "Light page")
        self.assertTrue(lines[-1].startswith("[[표]]"))
        with mock.patch.object(pdf_layout, "MAX_SECONDS", -1):   # 처음부터 상한을 넘은 것으로
            lines = self.layout([light])
        self.assertEqual(lines[0], "Light page")
        self.assertFalse(any(x.startswith("[[표]]") for x in lines))

    def test_repeated_shadow_text_collapsed(self):
        """pypdf 가 입체 글씨를 그림자 수만큼 되풀이해 뽑은 장 제목 → 한 번 (실제 문서 42)"""
        from .docs.pdf_layout import REPEAT
        self.assertEqual(REPEAT.sub(r"\1", "Ⅰ 일반사항일반사항일반사항일반사항            일반사항"), "Ⅰ 일반사항")
        self.assertEqual(REPEAT.sub(r"\1", "Ⅱ 입찰 및 계약입찰 및 계약입찰 및 계약   입찰 및 계약"), "Ⅱ 입찰 및 계약")
        self.assertEqual(REPEAT.sub(r"\1", "사업 사업 내용"), "사업 사업 내용")   # 두 번은 그대로

    def test_table_in_cell(self):
        """칸 안의 표: 글이 한 번만, 칸 글은 표 위 글 + 안쪽 표 줄 + 표 아래 글, 'tb' 로 안쪽 표 모양"""
        from .docs import layout
        outer = [("line", 100, 700, 500, 700), ("line", 100, 580, 500, 580),
                 ("line", 100, 700, 100, 580), ("line", 500, 700, 500, 580), ("line", 200, 700, 200, 580),
                 ("text", 105, 686, "Left")]
        inner = [("line", 220, 670, 480, 670), ("line", 220, 650, 480, 650), ("line", 220, 630, 480, 630),
                 ("line", 220, 670, 220, 630), ("line", 480, 670, 480, 630), ("line", 350, 670, 350, 630),
                 ("text", 225, 656, "a"), ("text", 355, 656, "b"), ("text", 225, 636, "c"), ("text", 355, 636, "d")]
        lines = self.layout([outer + inner + [("text", 210, 686, "Intro"), ("text", 210, 595, "Outro")]])
        tables = [x for x in lines if x.startswith("[[표]]")]
        self.assertEqual(len(tables), 1)
        cell = next(c for c in layout.decode(tables[0])["cells"] if c["c"] == 1)
        self.assertEqual(cell["t"], "Intro\na │ b\nc │ d\nOutro")
        (e,) = layout.inner_tables(cell)
        self.assertEqual((e["at"], e["tbl"]["nr"], e["tbl"]["nc"]), (1, 2, 2))

    def test_join_across_pages(self):
        """앞 쪽 아래까지 온 표와 다음 쪽 위의 같은 열 표: 첫 행이 다르면 이어진 표로 하나, 같으면 따로
        (요구사항 표가 쪽마다 하나씩이면 첫 행이 같음 → 이으면 둘째 표의 첫 행이 머리글로 빠짐)"""
        first = open_table(140, [("Name", "Value"), ("A", "1")])
        go_on = open_table(800, [("B", "2"), ("C", "3")])
        again = open_table(800, [("Name", "Value"), ("D", "4")])
        joined = [x for x in self.layout([first, go_on]) if x.startswith("[[표]]")]
        self.assertEqual(len(joined), 1)
        self.assertEqual([c[4] for c in self.cells(joined[0])], ["Name", "Value", "A", "1", "B", "2", "C", "3"])
        apart = [x for x in self.layout([first, again]) if x.startswith("[[표]]")]
        self.assertEqual(len(apart), 2)
        self.assertEqual(self.cells(apart[1])[0][4], "Name")

    def test_cell_style(self):
        """칸 서식: 칠한 사각형 → 'bg', 굵은 글꼴·겹쳐 찍은 굵은 글씨 → 'b', 칸 가운데·오른쪽 글 → 'al', 글자 크기 'sz'"""
        page = open_table(700, [("Name", "Value"), ("A", "1"), ("Sum", "9")], head=0.75)
        # 셋째 행: 오른쪽 칸 '9'를 오른쪽 끝에, 왼쪽 칸 'Sum'을 가운데에 다시 놓고, 'Sum'은 겹쳐 찍어 굵게 (한글 PDF 방식)
        page = [c for c in page if c[-1] not in ("Sum", "9")]
        page += [("text", 141, 646, "Sum"), ("text", 141.3, 646, "Sum"), ("text", 492, 646, "9")]   # Sum 너비 약 18pt
        lines = self.layout([page])
        from .docs import layout
        cells = {c["t"]: c for c in layout.decode(lines[0])["cells"]}
        self.assertEqual({k: cells["Name"].get(k) for k in ("bg", "b", "sz")}, {"bg": "BFBFBF", "b": 1, "sz": 10.0})
        self.assertEqual({k: cells["A"].get(k) for k in ("bg", "b", "al")}, {"bg": None, "b": None, "al": None})
        self.assertEqual((cells["Sum"].get("b"), cells["Sum"].get("al")), (1, "c"))
        self.assertEqual(cells["9"].get("al"), "r")

    def test_cell_borders(self):
        """칸 선 'bd' [왼, 위, 오른, 아래]: 굵은 선·점선·이중선(두 줄로 그은 것)·흰 선(칠한 칸 사이 구분선이라 흰 실선). 보통 가는 선뿐인 칸은 'bd' 없음.
        열린 표의 바깥 변은 find_tables 가 더한 선이 아니라 원본대로 선 없음"""
        from .docs import layout
        x0, mid, x1 = 100, 300, 500
        page = [("line", x0, 700, x1, 700, 1.5),                      # 위: 굵은 선
                ("line", x0, 680, x1, 680, 0.5, "[3 2] 0"),          # 1·2행 사이: 점선(긴 점)
                ("line", x0, 660, x1, 660),                           # 2·3행 사이: 보통 선
                ("line", x0, 640, x1, 640, 0.6), ("line", x0, 637.3, x1, 637.3, 0.6),   # 아래: 이중선
                ("line", x0, 700, x0, 637.3), ("line", x1, 700, x1, 637.3), ("line", mid, 700, mid, 637.3),
                ("line", mid, 700, mid, 680, 0.5, None, 1),           # 1행 가운데 세로선 위에 흰 선 (나중에 그은 것)
                ("text", x0 + 5, 686, "A"), ("text", mid + 5, 686, "B"), ("text", x0 + 5, 666, "C"),
                ("text", mid + 5, 666, "D"), ("text", x0 + 5, 646, "E"), ("text", mid + 5, 646, "F")]
        (line,) = [x for x in self.layout([page]) if x.startswith("[[표]]")]
        cells = {c["t"]: c for c in layout.decode(line)["cells"]}
        thin = ["single", 0.5, "000000"]
        self.assertEqual(cells["A"]["bd"], [thin, ["single", 1.5, "000000"], ["single", 0.5, "FFFFFF"], ["dashed", 0.5, "000000"]])
        self.assertEqual(cells["B"]["bd"][0], ["single", 0.5, "FFFFFF"])
        self.assertEqual(cells["C"]["bd"], [thin, ["dashed", 0.5, "000000"], thin, thin])
        self.assertEqual(cells["E"]["bd"][3][0], "double")
        plain = [x for x in self.layout([open_table(700, [("Name", "Value"), ("A", "1")])]) if x.startswith("[[표]]")]
        got = {c["t"]: c.get("bd") for c in layout.decode(plain[0])["cells"]}
        self.assertEqual(got["Name"], [None, thin, thin, thin])     # 열린 표: 바깥 왼쪽 선 없음
        self.assertEqual(got["Value"], [thin, thin, None, thin])
        closed = open_table(700, [("Name", "Value"), ("A", "1")]) + [("line", 100, 700, 100, 660), ("line", 500, 700, 500, 660)]
        line = [x for x in self.layout([closed]) if x.startswith("[[표]]")][0]
        self.assertFalse(any("bd" in c for c in layout.decode(line)["cells"]))   # 보통 표 → Word 기본선

    def test_cell_runs(self):
        """칸 안 부분 모양 'rn': 굵은 낱말·기울인 글자(글자 행렬)·밑줄(글자 바로 아래 짧은 선)이 섞이면 부분마다.
        칸 글 전체가 기울임이면 'rn' 없이 칸 키 'i'. 칸 아래 변(칸 선)에 붙은 글은 밑줄이 아님"""
        from .docs import layout
        x0, mid, x1 = 100, 300, 500
        page = [("line", x0, y, x1, y) for y in (700, 670, 640)] + [("line", x, 700, x, 640) for x in (x0, mid, x1)]
        # 아래 변은 이중선: 안쪽 선(642.7)은 칸 안에 들어오고 두 토막이라 칸 양 끝에 닿지 않음 → 칸 변 자리라서 밑줄이 아님
        page += [("line", x0, 642.7, 200, 642.7), ("line", 200, 642.7, x1, 642.7)]
        page += [("text", 105, 682, "Plain"), ("bold", 140, 682, "Bold"),
                 ("italic", 305, 682, "Slant"), ("text", 340, 682, "Line"), ("line", 340, 680.5, 359, 680.5),
                 ("text", 105, 645, "Low"),            # 이중선 안쪽 선에 거의 붙은 글
                 ("italic", 305, 652, "All")]
        (line,) = [x for x in self.layout([page]) if x.startswith("[[표]]")]
        cells = {c["t"]: c for c in layout.decode(line)["cells"]}
        self.assertEqual(cells["Plain Bold"]["rn"], [{"t": "Plain ", "sz": 10.0}, {"t": "Bold", "b": 1, "sz": 10.0}])
        self.assertEqual(cells["Slant Line"]["rn"], [{"t": "Slant ", "i": 1, "sz": 10.0}, {"t": "Line", "u": 1, "sz": 10.0}])
        self.assertEqual((cells["All"].get("i"), cells["All"].get("rn")), (1, None))
        self.assertEqual((cells["Low"].get("u"), cells["Low"].get("rn")), (None, None))

    def test_cell_letter_spacing(self):
        """자간 'ls': 낱말 안 글자 사이 간격(PDF 의 Tc). 칸 전체가 같으면 칸 키 'ls', 부분마다 다르면 'rn'. 보통 글은 자간 없음"""
        from .docs import layout
        page = [("line", 100, y, 500, y) for y in (700, 670)] + [("line", x, 700, x, 670) for x in (100, 300, 500)]
        page += [("text", 105, 682, "Tight", -0.5),
                 ("text", 305, 682, "Wide", 1.0), ("text", 360, 682, "Normal")]
        (line,) = [x for x in self.layout([page]) if x.startswith("[[표]]")]
        cells = {c["t"]: c for c in layout.decode(line)["cells"]}
        self.assertEqual((cells["Tight"].get("ls"), cells["Tight"].get("rn")), (-0.5, None))
        self.assertEqual(cells["Wide Normal"]["rn"], [{"t": "Wide ", "sz": 10.0, "ls": 1.0}, {"t": "Normal", "sz": 10.0}])
        self.assertNotIn("ls", cells["Wide Normal"])

    def test_word_spacing_snaps_and_fills(self):
        """낱말 자간: 칸 간격을 0.13pt 넘게 벌어진 곳에서 무리로 나누고 낱말은 가까운 무리 평균(한글 PDF 는 위치를 0.12pt 단위로
        찍어 같은 자간이 -0.6·-0.72 로 흔들림). 한글 칸에서 한글 없는 낱말·글자 하나짜리·기울인 낱말은 앞 낱말 값. 0.08pt 미만은 없음"""
        from .docs.pdf_layout import _word_spacing

        def word(gaps, text="가", skew=False):
            chars, x = [], 0.0
            for g in [0.0] + list(gaps):
                x += g
                chars.append({"text": text, "x0": x, "x1": x + 10, "matrix": (1, 0, 0.3 if skew else 0, 1, 0, 0)})
                x += 10
            return {"chars": chars}
        # 실제 한글 PDF 간격 -0.6·-0.72 (평균 -0.64 → -0.65). 따로 반올림하면 -0.6·-0.7 로 나뉨. 기울인 낱말은 상자가 넓어 -3.9
        ws = [word([-0.6, -0.72, -0.6]), word([-0.72]), word([]), word([-3.9, -3.9], skew=True), word([0.03, 0.04], "a"),
              word([-1.5, -1.5])]
        got = _word_spacing(ws)
        self.assertEqual([got[id(w)] for w in ws], [-0.65, -0.65, -0.65, -0.65, -0.65, -1.5])
        latin = [word([0.03, 0.04], "a"), word([0.02], "b")]   # 한글 없는 칸: 모든 간격, 0.08pt 미만은 없음
        self.assertEqual(set(_word_spacing(latin).values()), {0})

    def test_cell_vertical_align(self):
        """칸 세로 정렬 'va': 글 위·아래 빈 곳에서 표 안 가장 작은 빈 곳(글이 칸을 채운 칸)을 빼고 봄.
        위는 적지 않음(Word 기본), 글이 칸을 채운 칸은 정한 칸들의 대부분(여기서는 셋이 다 달라 위)"""
        from .docs import layout
        xs = (100, 200, 300, 400)
        page = [("line", xs[0], y, xs[-1], y) for y in (700, 680, 600)] + [("line", x, 700, x, 600) for x in xs]
        page += [("text", 105, 686, "R1"), ("text", 205, 686, "R2"), ("text", 305, 686, "R3"),
                 ("text", 105, 668, "Top"), ("text", 205, 636, "Mid"), ("text", 305, 604, "Bot")]
        (line,) = [x for x in self.layout([page]) if x.startswith("[[표]]")]
        va = {c["t"]: c.get("va") for c in layout.decode(line)["cells"]}
        self.assertEqual(va, {"R1": None, "R2": None, "R3": None, "Top": None, "Mid": "c", "Bot": "b"})

    def test_join_cut_side_thin(self):
        """쪽을 넘어 이은 표: 잘린 변(앞 표 마지막 행 아래·뒤 표 첫 행 위)에 선이 없으면 보통 선(이은 표 가운데가 비지 않게),
        그 칸은 세로 정렬 판단에서 뺌"""
        from .docs.pdf_layout import _join
        thin = ["single", 0.5, "000000"]
        a = {"nr": 1, "nc": 1, "ys": [0, 20], "cells": [{"r": 0, "c": 0, "rs": 1, "cs": 1, "t": "A", "bd": [thin, thin, thin, None]}]}
        b = {"nr": 1, "nc": 1, "ys": [0, 20], "cells": [{"r": 0, "c": 0, "rs": 1, "cs": 1, "t": "B", "bd": [None, None, thin, thin]}]}
        _join(a, b)
        self.assertNotIn("bd", a["cells"][0])
        self.assertEqual(a["cells"][1]["bd"], [None, thin, thin, thin])
        self.assertTrue(all(c.get("_cut") for c in a["cells"]))

    def test_join_repeated_head_row(self):
        """쪽을 넘는 표의 첫 행이 같아도 머리글 모양(모든 칸 배경 또는 굵게)이면 잇고 'hd', 다음 쪽 머리글 행은 뺌.
        머리글 모양이 아니면 전처럼 따로 (test_join_across_pages)"""
        first = open_table(140, [("Name", "Value"), ("A", "1")], head=0.75)
        again = open_table(800, [("Name", "Value"), ("B", "2")], head=0.75)
        tables = [x for x in self.layout([first, again]) if x.startswith("[[표]]")]
        self.assertEqual(len(tables), 1)
        from .docs import layout
        self.assertEqual(layout.decode(tables[0]).get("hd"), 1)
        self.assertEqual([c[4] for c in self.cells(tables[0])], ["Name", "Value", "A", "1", "B", "2"])
        # 요구사항 표가 쪽마다 하나씩 (첫 행도 칠하고, 본문의 항목 이름 칸 'Kind' 도 칠해 되풀이): 이으면 둘째 요구사항이 사라짐
        req = lambda top, v: (open_table(top, [("ID", "SFR-1"), ("Kind", v)], head=0.75)
                              + [("fill", 100, top - 40, 200, top - 20, 0.9)])
        tables = [x for x in self.layout([req(140, "a"), req(800, "b")]) if x.startswith("[[표]]")]
        self.assertEqual(len(tables), 2)

    def test_no_table_keeps_text(self):
        """표가 없어도 글 줄을 돌려줌 (빈 글이면 마법사가 단계마다 다시 만듦)"""
        self.assertEqual(self.layout([[("text", 100, 700, "Only text")]]), ["Only text"])


class LayoutLaterTests(TestCase):
    """화면에서 올린 PDF 의 표 모양 글을 백그라운드로 (store.layout_later). 만드는 중에는 layout_text 가 그 자리에서
    다시 만들지 않고 빈 글, 끝나면 저장되고 wait_layout 이 돌려줌"""

    def setUp(self):
        import tempfile
        from pathlib import Path
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(override_settings(BASE_DIR=self.tmp, LAYOUT_BACKGROUND=True))
        (self.tmp / "원본").mkdir()
        self.orig = self.tmp / "원본" / "a.pdf"
        self.orig.write_bytes(b"%PDF-1.4")
        n = Notice.objects.create(source=Source.MANUAL, notice_no="N1", title="t")
        self.d = Document.objects.create(notice=n, file_name="a.pdf", path="원본/a.pdf", text="글")

    def test_background_then_saved(self):
        from unittest import mock
        from . import store
        jobs = []
        with mock.patch.object(store, "layout_of", return_value="표 모양") as made, \
                mock.patch.object(store._LAYOUT_POOL, "submit", side_effect=lambda *a: jobs.append(a)):
            with self.captureOnCommitCallbacks(execute=True):
                store.layout_later(self.d, self.orig)
                self.assertEqual(jobs, [])              # 트랜잭션이 끝난 뒤에 시작
                self.assertFalse(store.layout_pending(self.d))   # 되돌려질 수 있는 동안은 '만드는 중'도 아님
            self.assertTrue(store.layout_pending(self.d))
            self.assertEqual(store.layout_text(self.d), "")   # 만드는 중: 그 자리에서 만들지 않음
            self.assertFalse(store.wait_layout(self.d, 0.01))
            made.assert_not_called()
            fn, *args = jobs[0]
            with mock.patch("django.db.connection.close"):   # 테스트 DB 연결은 닫지 않음
                fn(*args)
        self.assertFalse(store.layout_pending(self.d))
        self.assertTrue(store.wait_layout(self.d, 0))
        self.assertEqual(self.d.layout, "표 모양")

    def test_not_pdf_or_disabled_builds_now(self):
        from unittest import mock
        from . import store
        with mock.patch.object(store, "layout_of", return_value="표 모양"), \
                mock.patch.object(store._LAYOUT_POOL, "submit") as submit, override_settings(LAYOUT_BACKGROUND=False):
            store.layout_later(self.d, self.orig)
        submit.assert_not_called()
        self.d.refresh_from_db()
        self.assertEqual(self.d.layout, "표 모양")
        self.assertFalse(store.layout_pending(self.d))


class ConfirmHighlightTests(StaffMixin, TestCase):
    """자동으로 채운 세부내용은 사람이 '확인함'을 누를 때까지 화면·Word·엑셀에 노란색"""
    def setUp(self):
        super().setUp()
        self.d = Draft.objects.create(owner=self.user, title="확인 사업", system="ERP", biz_type="고도화")
        from .models import DraftItem
        self.auto = DraftItem.objects.create(draft=self.d, category="SFR", seq=1, name="근태관리",
                                             detail="○ 출퇴근 관리 기능", assist="std")
        self.mine = DraftItem.objects.create(draft=self.d, category="SFR", seq=2, name="직접 쓴 것",
                                             detail="○ 내가 쓴 기능", assist="manual")

    def word_fills(self, url):
        from docx import Document as Docx
        doc = Docx(io.BytesIO(self.client.get(url).content))
        out = {}
        for t in doc.tables:
            for row in t.rows:
                for c in row.cells:
                    shd = c._tc.tcPr.find(qn("w:shd")) if c._tc.tcPr is not None else None
                    if shd is not None and shd.get(qn("w:fill")) == "FFF1A8":
                        out[c.text] = all(r.font.highlight_color is not None for p in c.paragraphs for r in p.runs)
        return out, "\n".join(p.text for p in doc.paragraphs)

    def test_unconfirmed_highlighted_until_confirmed(self):
        from openpyxl import load_workbook
        self.assertTrue(self.auto.needs_check)
        self.assertFalse(self.mine.needs_check)
        r = self.client.get(f"/drafts/{self.d.pk}/")
        self.assertContains(r, "아직 확인하지 않은 세부내용이 1개")
        self.assertContains(r, 'class="pre unchecked"', count=1)
        fills, paras = self.word_fills(f"/drafts/{self.d.pk}/export.docx")
        self.assertEqual(fills, {"○ 출퇴근 관리 기능": True})     # 칸 색 + 형광펜, 직접 쓴 것은 안 칠함
        self.assertIn("노란색 세부내용은", paras)
        self.assertEqual(list(self.word_fills(f"/drafts/{self.d.pk}/rfp.docx")[0]), ["○ 출퇴근 관리 기능"])
        ws = load_workbook(io.BytesIO(self.client.get(f"/drafts/{self.d.pk}/export.xlsx").content)).active
        self.assertEqual([ws.cell(r, 5).fill.fgColor.rgb[-6:] if ws.cell(r, 5).fill.fill_type else None for r in (2, 3)],
                         ["FFF1A8", None])
        # 확인함 → 표시 없어짐, 확인 취소 → 다시
        self.client.post(f"/drafts/{self.d.pk}/items/{self.auto.pk}/confirm/")
        self.auto.refresh_from_db()
        self.assertTrue(self.auto.confirmed)
        self.assertEqual(self.word_fills(f"/drafts/{self.d.pk}/export.docx")[0], {})
        self.assertNotContains(self.client.get(f"/drafts/{self.d.pk}/"), "아직 확인하지 않은")
        self.client.post(f"/drafts/{self.d.pk}/items/{self.auto.pk}/confirm/", {"undo": "1"})
        self.auto.refresh_from_db()
        self.assertFalse(self.auto.confirmed)

    def test_item_form_checkbox_and_viewer_cannot_confirm(self):
        url = f"/drafts/{self.d.pk}/items/{self.auto.pk}/"
        data = {"category": "SFR", "name": "근태관리", "detail": "○ 출퇴근 관리 기능", "assist": "std",
                "base_rev": self.auto.rev, "confirmed": "on"}
        self.client.post(url, data)
        self.auto.refresh_from_db()
        self.assertTrue(self.auto.confirmed)
        other = __import__("django.contrib.auth.models", fromlist=["User"]).User.objects.create_user("v1", password="pw-test-only")
        self.client.force_login(other)
        self.assertEqual(self.client.post(f"/drafts/{self.d.pk}/items/{self.auto.pk}/confirm/", {"undo": "1"}).status_code, 404)


class DraftLintTests(SimpleTestCase):
    """초안 점검: 다른 제안요청서에서 가져온 글의 찌꺼기·중복 (2026-12-14 예시 초안의 실제 문구)"""
    def item(self, name, detail, category="SFR", definition="", output="", seq=1, pk=None):
        from types import SimpleNamespace
        return SimpleNamespace(name=name, detail=detail, suggested_detail="", category=category, definition=definition,
                               output=output, seq=seq, pk=pk or seq)

    def warns(self, *a, biz="신규 구축", **kw):
        return " / ".join(drafting.leftover_warnings(self.item(*a, **kw), biz))

    def test_leftovers(self):
        self.assertIn("자리표시", self.warns("기준정보", "◦ 근로세액 세율([수치]%)\n◦ 계좌 관리"))
        self.assertIn("잘린 채", self.warns("연말정산", "◦ 관련 정보(세율, 공제요건\n◦ 관련 정보(세율, 공제요건 등)의 업데이트"))
        self.assertIn("다른 장 제목", self.warns("품질보증", "◦ 지시를 이행하여야 함 바. 운영 및 유지보수 요구사항", "QUR"))
        self.assertIn("다른 장 제목", self.warns("프로젝트 관리", "◦ 보고체계를 수행하여야 함\n◦ 프로젝트 지원 요구사항", "PMR"))
        # 아래 하위 줄이 있는 '○○ 요구사항'은 묶음 제목
        self.assertNotIn("다른 장 제목", self.warns("포탈", "◦ 포탈 요구사항\n  - 메뉴 추가 설정"))
        self.assertIn("글머리가 겹친", self.warns("인력", "◦ - 추진조직 구성방안\n  - 사전 승인", "PMR"))
        self.assertIn("목록이 없음", self.warns("표준 준수", "◦ 아래와 같은 표준을 준수하여야 함\n◦ 보안 지침", "COR"))
        self.assertIn("한 줄뿐", self.warns("구매관리", "◦ 구매관리"))
        self.assertEqual(self.warns("구매관리", "◦ 구매관리", "PSR"), "")

    def test_foreign_project(self):
        w = self.warns("시스템 구성", "◦ 수량 : 사용자 라이선스(그룹웨어 포함) 70명\n◦ 타 클라우드 서버에 구축", "ECR")
        self.assertIn("'70명'", w)
        self.assertIn("타 클라우드", w)
        self.assertIn("장비 구매", self.warns("하자보수", "◦ 하자 발생 시 장비 신품 교체\n◦ 1년", "PSR"))
        self.assertNotIn("장비 구매", self.warns("하자보수", "◦ 하자 발생 시 장비 신품 교체\n◦ 1년", "PSR", biz="장비 구매"))

    def test_mismatch(self):
        self.assertIn("명칭과 정의", self.warns("회계관리 프로세스 관리", "◦ 자산등록\n◦ 감가상각",
                                           definition="유·무형 자산의 등록, 변동 및 감가상각을 관리하는 기능"))
        self.assertNotIn("명칭과 정의", self.warns("전자결재", "◦ 결재처리\n◦ 결재선", definition="문서 기안, 결재선 관리 기능"))
        self.assertIn("PSR", self.warns("교육계획 수립", "◦ 교육계획서 제출\n◦ 사용자 교육 실시"))
        self.assertIn("산출정보", self.warns("하자보수", "◦ 무상 하자보증 1년\n◦ 결함 보수", "PSR",
                                          output="교육계획서, 교육결과서, 사용자/운영자 매뉴얼"))
        self.assertNotIn("산출정보", self.warns("데이터 표준", "◦ 표준 수립\n◦ 표준 준수", "DAR",
                                             output="데이터 구조관리 방안(매뉴얼, 가이드 등)"))

    def test_duplicates(self):
        items = [self.item("세무관리", "◦ 원천세 신고\n  - 신고서 작성\n◦ 연말정산\n  - 세액 계산", seq=2),
                 self.item("사회보험 관리", "◦ 사회보험관리", seq=21),
                 self.item("4대보험 관리", "◦ 등급 관리\n◦ 현황", seq=24),
                 self.item("연말정산", "◦ 온라인 신청\n◦ 시뮬레이션", seq=29),
                 self.item("프로젝트 관리", "◦ 일정 관리\n◦ 보고", "PMR", seq=1, pk=99)]
        w = drafting.duplicate_warnings(items)
        self.assertEqual(len(w), 2, w)
        self.assertIn("SFR-002 '세무관리' 안에 '연말정산'", w[0])
        self.assertIn("SFR-021", w[1])
        self.assertIn("SFR-024", w[1])


class ScopeCoverageTests(SimpleTestCase):
    """사업 범위·목표 글과 요구사항 대조 (2026-12-14 예시 초안 8번의 범위·목표)"""
    def it(self, cat, name, detail):
        from types import SimpleNamespace
        return SimpleNamespace(category=cat, name=name, definition="", detail=detail, suggested_detail="")

    def gaps(self, meta, items):
        from types import SimpleNamespace

        from . import coverage
        return coverage.scope_gaps(SimpleNamespace(meta=meta), items)

    def test_example_draft(self):
        meta = {"scope": "재무회계, 관리회계, 예산관리 모듈 구축\r\n구매·자재·계약 모듈 구축\r\n"
                         "전자결재·그룹웨어 등 내외부 시스템 연계\r\n기존 시스템 데이터 이관 및 검증",
                "goal": "모바일 결재·조회 및 경영정보 대시보드 제공"}
        items = [self.it("SFR", "결산/재무제표 관리", "◦ 손익계산서·원가보고서 조회 기능"),
                 self.it("SFR", "예산편성 관리", "◦ 본예산 편성"),
                 self.it("SFR", "구매관리", "◦ 구매 요청"),
                 self.it("SFR", "전자결재", "◦ 결재처리\n◦ 급여 연계"),
                 self.it("SFR", "급여 기준", "◦ 정규직, 계약직 급여 기준"),
                 self.it("DAR", "데이터 표준", "◦ 데이터 값 검증")]
        got = {g["name"]: g for g in self.gaps(meta, items)}
        # 결산의 '원가보고서'는 관리회계가 아님, '계약직'은 계약이 아님, 기능의 '급여 연계'는 연계 요구사항이 아님
        self.assertEqual(list(got), ["관리회계", "자재", "계약", "전자결재 연계", "그룹웨어 연계", "데이터 이관",
                                     "모바일 결재", "경영정보 대시보드"])
        self.assertEqual(got["전자결재 연계"]["category"], "SIR")
        self.assertTrue(got["전자결재 연계"]["no_sir"])
        self.assertEqual(got["데이터 이관"]["category"], "DAR")
        self.assertEqual(got["데이터 이관"]["missing"], ["이관"])
        self.assertEqual(got["모바일 결재"]["missing"], ["모바일"])

    def test_covered(self):
        meta = {"scope": "구매·자재 모듈 구축\r\n그룹웨어 연계", "goal": "모바일 결재 확대"}
        items = [self.it("SFR", "자재관리", "◦ 입고·출고 관리"), self.it("SFR", "발주 관리", "◦ 발주서 작성"),
                 self.it("SFR", "모바일 결재", "◦ 모바일 결재 기능"),
                 self.it("SIR", "그룹웨어 연계", "◦ 그룹웨어와 조직 동기화")]
        self.assertEqual(self.gaps(meta, items), [])
        self.assertEqual(self.gaps({}, items), [])


class SkeletonTests(SimpleTestCase):
    def test_default_text_passes_lint(self):
        """기본 문구는 자리표시 말고는 초안 점검에 걸리지 않고, 주제마다 정의가 있음 (2026-12-15 문구 검토)"""
        from .models import DraftItem
        for key, t in skeleton.TOPICS.items():
            self.assertTrue(t.definition, key)
            it = DraftItem(category=t.category, name=t.name, definition=t.definition, output=t.output,
                           detail=skeleton.detail(t, style.DEFAULT))
            self.assertEqual([w for w in drafting.lint(it, [], "신규 구축") if "자리표시" not in w], [], key)
        privacy = skeleton.detail(skeleton.TOPICS["privacy"])
        self.assertIn("비밀번호는 일방향 암호화", privacy)   # 안전성 확보조치 기준: 비밀번호는 복호화되지 않게

    def it(self, cat, name, detail=""):
        from types import SimpleNamespace
        return SimpleNamespace(category=cat, name=name, definition="", detail=detail, suggested_detail="")

    def test_missing(self):
        from . import skeleton
        items = [self.it("DAR", "자료이관"), self.it("SIR", "그룹웨어 연계"), self.it("SER", "보안", "◦ 개인정보 암호화"),
                 self.it("PER", "오류 응답시간"), self.it("SFR", "교육계획 수립", "◦ 사용자 교육")]
        got = [t.key for t in skeleton.missing("신규 구축", items)]
        self.assertNotIn("migration", got)
        self.assertNotIn("interface", got)
        self.assertNotIn("privacy", got)
        self.assertIn("response", got)    # 오류 응답시간은 화면 응답시간이 아님
        self.assertIn("education", got)   # 교육은 프로젝트 지원(PSR)에서 찾음
        self.assertEqual(skeleton.missing("모를 때", items), [])
        self.assertEqual([t.key for t in skeleton.missing("ISP·컨설팅", [])], ["asis", "tobe", "roadmap", "privacy", "project"])

    def test_detail_and_slots_flagged(self):
        from . import skeleton
        t = skeleton.TOPICS["migration"]
        d = skeleton.detail(t, style.DEFAULT)
        self.assertTrue(d.startswith(style.DEFAULT.bullet + " "))
        self.assertIn("\n  - 이관 대상", d)
        w = drafting.leftover_warnings(self.it("DAR", t.name, d))
        self.assertTrue(any("자리표시" in x for x in w), w)


class ScopeKeywordTests(SimpleTestCase):
    def test_scope_keywords(self):
        rows = [{"name": "구매관리", "checked": False}, {"name": "인사정보 관리", "checked": True},
                {"name": "전표관리", "checked": True}]
        res = {"groups": [("SFR", "기능", rows)]}
        meta = {"scope": "재무회계, 관리회계 모듈 구축\r\n인사·구매자재 모듈\r\n전자결재 연계\r\n사용자 교육 및 안정화 지원",
                "goal": "클라우드 기반 인프라\r\n경영정보 대시보드 제공"}
        # 재무회계 ← 전표, 인사 ← 인사정보 (체크됨), 구매는 후보에 있어도 체크 안 됐으므로 넣음
        self.assertEqual(wizard.scope_keywords(res, meta), ["관리회계", "구매", "자재", "경영정보 대시보드"])
