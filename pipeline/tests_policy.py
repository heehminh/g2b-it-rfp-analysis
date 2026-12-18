"""T-12 리포트 1부 '제도·지침 변화' (pipeline.policy). 제목은 2026-11·12 실제 기사"""
import io
from datetime import date

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from . import policy, report
from .models import NewsArticle, OrgReport, PolicyIgnore, Report


def art(title, day, press="전자신문", n=[0]):
    n[0] += 1
    return NewsArticle.objects.create(title=title, link=f"https://example.com/{n[0]}", title_key=f"k{n[0]}",
                                      source="Google 뉴스", press=press, day=day)


class PolicyTests(TestCase):
    def test_keeps_public_it_rules_and_drops_the_rest(self):
        keep = ["편리함 넘어 신뢰 목표… 행안부, ‘공공 AI 서비스 UI·UX 가이드라인’ 배포",
                "700억 이상 `공공 IT` 사업에 대기업 뛰어든다…국회 과방위, SW진흥법 개정안 의결",
                "“AI 개발비 제대로 받자”…KOSA, AI사업 대가산정 기준 마련 추진",
                "개인정보위, 위험 기반 안전조치 및 AI 보안을 강화하는 「개인정보의 안전성 확보조치 기준 안내서」 개정",
                "과기정통부 '에이전틱 AI 제로트러스트 안내서' 발간...“절대 믿지 말고, 계속 검증하라\""]
        drop = ["美민주당, 'AI패권 중시' 트럼프 맞서 10개항 규제 지침 발표",
                "중랑구, 직원 1500여 명에 AI 에이전트 지침 '두부' 배포",
                "조선소 AI 안전관리 첫 기준 마련…개인정보 보호·영상정보 파기 원칙",
                "[현장] 국내 항만 크레인 56.9% 중국산…해수부, 사이버보안 의무화 법 개정 검토",
                "금융위원장 이억원 \"AI 전환 관련 제도 개선으로 금융산업 성장 지평 넓히겠다\"",
                "되고시스템 ‘되고세이퍼 GO’, 공공 클라우드 보안인증 획득",          # '고시'스템
                "[윤성임 AI활용법] AI 에이전트 도입의 승부처는 모델이 아닌 하네스다 - 과기정통부 제로트러스트와 국정원 지침"]
        for t in keep:
            self.assertTrue(policy.is_policy(t), t)
        for t in drop:
            self.assertFalse(policy.is_policy(t), t)
        self.assertFalse(policy.is_policy("개인의 생성형 AI 모델 활용 가이드라인, 정부 방침", press="브런치스토리"))

    def test_ministry_press_release_counts_its_feed_as_issuer(self):
        """T-7: 부처 보도자료 피드 제목에는 부처 이름이 없는 일이 많음 → 언론사(=부처)로 주체를 봄"""
        t = "소프트웨어사업 평가제도 개선 가이드라인 배포"
        self.assertFalse(policy.is_policy(t, "전자신문"))
        self.assertTrue(policy.is_policy(t, "조달청"))
        art(t, date(2026, 11, 20), press="조달청")
        self.assertEqual(policy.month(date(2026, 11, 1))["items"][0]["issuer"], "조달청")

    def test_stage_and_kind(self):
        self.assertEqual(policy.stage("행안부, '공공 AI 서비스 UI/UX 가이드라인' 마련"), "나옴")
        self.assertEqual(policy.stage("개보위, AI개발 특례 시행령 입법예고...내년 1월4일까지"), "진행 중")
        self.assertEqual(policy.stage("KOSA, AI사업 대가산정 기준 마련 추진"), "진행 중")
        self.assertEqual(policy.kind("개보위, AI개발 특례 시행령 입법예고"), "법령")
        self.assertEqual(policy.kind("과기정통부 '에이전틱 AI 제로트러스트 안내서' 발간"), "지침")

    def test_same_announcement_is_one_row(self):
        d = date(2026, 11, 24)
        for t in ["편리함 넘어 신뢰 목표… 행안부, ‘공공 AI 서비스 UI·UX 가이드라인’ 배포",
                  "행안부, '공공 AI 서비스 UI/UX 가이드라인' 마련… AI 안내·선택 기준 제시",
                  "국민 편리하게... ‘공공 AI 서비스 UI/UX 가이드라인’ 마련",              # 기관 이름 없어도 같은 문서 이름
                  "KOSA, AI 사업 대가산정 로드맵 공개",
                  "KOSA, AI 사업 대가산정 기준 손본다…전문기술 비용 신설",
                  "개인정보위, 위험 기반 안전조치 및 AI 보안을 강화하는 「개인정보의 안전성 확보조치 기준 안내서」 개정",
                  "개인정보위, AI 개발 특례 시행령 입법예고…안전조치·심의절차 구체화"]:   # 같은 기관·'안전조치'가 겹쳐도 시행령 ≠ 안내서
            art(t, d)
        art("美민주당, 'AI패권 중시' 트럼프 맞서 10개항 규제 지침 발표", d)
        art("다음 달 소식: 조달청, 공공 SW 계약 지침 개정", date(2026, 12, 2))
        OrgReport.objects.create(identifier="1", title="에이전틱 AI 제로트러스트 안내서", publisher="과학기술정보통신부;",
                                 kind="trend", link="https://example.com/r1", day=d)
        OrgReport.objects.create(identifier="2", title="일본 경제산업성, 부정경쟁방지법 개정방안 구체화", publisher="한국지식재산연구원",
                                 kind="trend", link="https://example.com/r2", day=d)
        p = policy.month(date(2026, 11, 1))
        rows = {g["title"]: g for g in p["items"]}
        self.assertEqual((p["articles"], p["reports"], p["total"]), (7, 1, 5))
        ui = next(g for g in p["items"] if "UI" in g["title"])
        self.assertEqual((ui["n"], ui["issuer"], ui["stage"], ui["kind"]), (3, "행정안전부", "나옴", "지침"))
        self.assertEqual(next(g for g in p["items"] if "KOSA" in g["title"])["n"], 2)
        self.assertEqual(sum("개인정보위" in t for t in rows), 2)
        self.assertEqual(next(g for g in p["items"] if g["src"] == "report")["issuer"], "과학기술정보통신부")
        self.assertEqual(p["items"][0]["n"], 3)            # 기사 많은 순

    def test_differently_worded_news_on_one_law_is_one_row(self):
        """개인정보위 AI 특례 시행령: 기사마다 '특례'·'활용'·'개발' 중 한두 글자만 겹침 → 같은 기관·같은 법령 문서면 한 줄.
        '…위험평가 기준 마련'('기준'만 있어 종류 미정)이 다리가 되어 안전성 확보조치 안내서(지침)까지 합쳐지면 안 됨"""
        d = date(2026, 11, 23)
        law = ["개보위, AI개발 특례 시행령 입법예고...내년 1월4일까지",
               "AI 개인정보 활용 특례 구체화…개인정보위, 시행령 개정안 입법예고",
               "AI 개발에 개인정보 활용 길 열려… 개인정보위, 개정 시행령 입법 예고",
               "개인정보보호법 AI 특례 기준 만든다…시행령 개정안 입법예고",          # 기관 대신 법 이름
               "개인정보위, AI 개발에 개인정보 활용 허용…강화된 안전조치·위험평가 기준 마련"]
        guide = ["개인정보위, 위험 기반 안전조치 및 AI 보안을 강화하는 「개인정보의 안전성 확보조치 기준 안내서」 개정",
                 "개인정보위, 안전조치 안내서 개정…취약점 점검 의무 등 해설 추가"]
        for t in law + guide + ["\"스마트안경 촬영·녹음땐 알려야\"…개인정보위 가이드라인 추진"]:
            art(t, d)
        items = policy.month(date(2026, 11, 1))["items"]
        self.assertEqual(sorted((g["n"], g["kind"]) for g in items), [(1, "지침"), (2, "지침"), (5, "법령")])
        rows = {g["n"]: {g["title"], *(x["title"] for x in g["more"])} for g in items}
        self.assertEqual(rows[5], set(law))
        self.assertEqual(rows[2], set(guide))

    def test_report_page_and_policy_only_command(self):
        art("편리함 넘어 신뢰 목표… 행안부, ‘공공 AI 서비스 UI·UX 가이드라인’ 배포", date(2026, 11, 24))
        art("AI 에이전트 플랫폼 확산", date(2026, 11, 24))
        Report.objects.create(month="2026-11", data=report.build("2026-11", months=3))
        self.assertIn("policy", Report.objects.get(month="2026-11").data)
        d = Report.objects.get(month="2026-11").data
        d.pop("policy")
        d["ai"] = {"summary": ["남겨 둘 해설"]}
        Report.objects.filter(month="2026-11").update(data=d)
        out = io.StringIO()
        call_command("make_report", month="2026-11", policy_only=True, stdout=out)
        self.assertIn("제도·지침 변화: 1건", out.getvalue())
        d = Report.objects.get(month="2026-11").data
        self.assertEqual((d["policy"]["total"], d["ai"]["summary"]), (1, ["남겨 둘 해설"]))   # 다른 칸은 그대로
        self.client.force_login(get_user_model().objects.create_user("pol1", password="pw-Test-12345", is_active=True))
        page = self.client.get(reverse("pipeline:report"), {"month": "2026-11"}).content.decode()
        self.assertIn("제도·지침 변화", page)
        self.assertIn("공공 AI 서비스 UI·UX 가이드라인", page)
        self.assertNotIn("까지 다시 셈", page)
        d["as_of"], d["policy"]["as_of"] = "2026-11-20", "2026-11-25"     # T-6: 진행 중 리포트에 제도·지침만 나중에 다시 셈
        Report.objects.filter(month="2026-11").update(data=d)
        page = self.client.get(reverse("pipeline:report"), {"month": "2026-11"}).content.decode()
        self.assertIn("진행 중 · 11월 20일까지 자료", page)
        self.assertIn("11월 25일까지 다시 셈", page)
        d.pop("policy")                                    # 예전 리포트: 칸을 숨김
        Report.objects.filter(month="2026-11").update(data=d)
        page = self.client.get(reverse("pipeline:report"), {"month": "2026-11"}).content.decode()
        self.assertNotIn("제도·지침 변화", page)

    def test_staff_can_ignore_a_noise_row_and_restore_it(self):
        a1 = art("과기정통부 '에이전틱 AI 제로트러스트 안내서' 발간", date(2026, 11, 20))
        a2 = art("과기정통부, 에이전틱 AI 제로트러스트 안내서 공개", date(2026, 11, 21))
        art("편리함 넘어 신뢰 목표… 행안부, ‘공공 AI 서비스 UI·UX 가이드라인’ 배포", date(2026, 11, 24))
        art("AI 에이전트 플랫폼 확산", date(2026, 11, 24))
        d = report.build("2026-11", months=3)
        d["ai"] = {"summary": ["남겨 둘 해설"]}
        Report.objects.create(month="2026-11", data=d)
        row = next(g for g in d["policy"]["items"] if "제로트러스트" in g["title"])
        self.assertEqual((row["n"], set(row["links"])), (2, {a1.link, a2.link}))
        url = reverse("pipeline:report")
        user = get_user_model().objects.create_user("pol2", password="pw-Test-12345", is_active=True)
        self.client.force_login(user)
        self.assertNotIn("policy/ignore", self.client.get(url, {"month": "2026-11"}).content.decode())   # 일반 직원: 버튼 없음
        self.client.post(reverse("pipeline:policy_ignore"), {"month": "2026-11", "link": row["link"]})
        self.assertFalse(PolicyIgnore.objects.exists())                                                     # 일반 직원은 못 뺌
        user.is_staff = True
        user.save()
        page = self.client.get(url, {"month": "2026-11"}).content.decode()
        self.assertIn("policy/ignore", page)
        r = self.client.post(reverse("pipeline:policy_ignore"), {"month": "2026-11", "link": row["link"]})
        self.assertRedirects(r, url + "?month=2026-11#rp-pol-h", fetch_redirect_response=False)
        self.assertEqual(set(PolicyIgnore.objects.values_list("link", flat=True)), {a1.link, a2.link})
        d = Report.objects.get(month="2026-11").data
        self.assertEqual([g["title"] for g in d["policy"]["items"]],
                         ["편리함 넘어 신뢰 목표… 행안부, ‘공공 AI 서비스 UI·UX 가이드라인’ 배포"])
        self.assertEqual(d["ai"]["summary"], ["남겨 둘 해설"])                                            # 다른 칸은 그대로
        self.assertEqual(policy.month(date(2026, 11, 1))["total"], 1)                                     # 다시 계산해도 안 나옴
        page = self.client.get(url, {"month": "2026-11"}).content.decode()
        self.assertIn("제외한 묶음 1개", page)
        self.client.post(reverse("pipeline:policy_restore"), {"month": "2026-11", "rep": row["link"]})
        self.assertFalse(PolicyIgnore.objects.exists())
        self.assertEqual(Report.objects.get(month="2026-11").data["policy"]["total"], 2)

    def test_old_report_without_links_ignores_visible_articles(self):
        a1 = art("과기정통부 '에이전틱 AI 제로트러스트 안내서' 발간", date(2026, 11, 20))
        a2 = art("과기정통부, 에이전틱 AI 제로트러스트 안내서 공개", date(2026, 11, 21))
        d = report.build("2026-11", months=3)
        for g in d["policy"]["items"]:
            g.pop("links")
        Report.objects.create(month="2026-11", data=d)
        self.client.force_login(get_user_model().objects.create_user("pol3", password="pw-Test-12345", is_active=True,
                                                                     is_staff=True))
        self.client.post(reverse("pipeline:policy_ignore"), {"month": "2026-11", "link": d["policy"]["items"][0]["link"]})
        self.assertEqual(set(PolicyIgnore.objects.values_list("link", flat=True)), {a1.link, a2.link})
        self.assertEqual(Report.objects.get(month="2026-11").data["policy"]["total"], 0)
