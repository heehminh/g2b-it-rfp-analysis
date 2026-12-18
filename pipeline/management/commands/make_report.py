"""월간 동향 리포트 만들기

    python manage.py make_report              # 지난달 리포트 (이미 있으면 새로 계산해 덮어씀)
    python manage.py make_report --month 2026-11
    python manage.py make_report --month 2026-11 --ai          # 로컬 AI 해설(요약·검토·점검)도 붙임 (수 분)
    python manage.py make_report --month 2026-11 --ai-only     # 다시 계산하지 않고 AI 해설만 새로
    python manage.py make_report --month 2026-11 --policy-only # 다시 계산하지 않고 1부 '제도·지침 변화'만 새로 (몇 초)
    python manage.py make_report --month 2026-11 --prespec-only # 다시 계산하지 않고 2부 '본공고 전 사업'만 새로 (십여 초)
(매월 자동 생성은 collect_daily 가 지난달 것이 없을 때 한 번 만든다.)
"""
from django.core.management.base import BaseCommand, CommandError

from pipeline import llm, report
from pipeline.models import Report


class Command(BaseCommand):
    help = "월간 동향 리포트 만들기"

    def add_arguments(self, parser):
        parser.add_argument("--month", help="대상 월 YYYY-MM (기본: 지난달)")
        parser.add_argument("--ai", action="store_true", help="로컬 AI(Ollama) 해설도 붙임")
        parser.add_argument("--ai-only", action="store_true", help="저장된 리포트에 AI 해설만 새로 붙임")
        parser.add_argument("--policy-only", action="store_true", help="저장된 리포트에 제도·지침 변화만 새로 붙임")
        parser.add_argument("--prespec-only", action="store_true", help="저장된 리포트에 본공고 전 사업(사전규격 단계)만 새로 붙임")
        parser.add_argument("--model", help="해설 모델 (기본: settings.REPORT_MODEL)")

    def handle(self, *args, **o):
        month = o["month"] or report.previous_month()
        try:
            report.month_start(month)
        except ValueError:
            raise CommandError("--month 는 YYYY-MM 형식이어야 합니다.")
        if o["policy_only"]:
            obj = Report.objects.filter(month=month).first()
            if not obj:
                raise CommandError(f"{month} 리포트가 아직 없습니다. --policy-only 없이 먼저 만드세요.")
            p = report.add_policy(obj).data["policy"]
            self.stdout.write(f"{month} 제도·지침 변화: {p['total']}건 (기사 {p['articles']}건 · 유관기관 보고서 {p['reports']}건)")
            for g in p["items"][:p["show"]]:
                self.stdout.write(f"  [{g['stage']}] {g['issuer'] or '-'} · {g['title']} ({g['n']}건)")
            return
        if o["prespec_only"]:
            obj = Report.objects.filter(month=month).first()
            if not obj:
                raise CommandError(f"{month} 리포트가 아직 없습니다. --prespec-only 없이 먼저 만드세요.")
            p = report.add_prespec(obj).data["prespec"]
            self.stdout.write(f"{month} 본공고 전 사업: {p['n']}개 ({p['as_of']} 기준, 요구사항 있는 사업 {p['with_req']}개)")
            for r in p["rows"][:10]:
                self.stdout.write(f"  {r['day']} {report.won(r['amount'])} {r['sector']} · {r['name']} (요구사항 {r['n_req']}개)")
            self.stdout.write("  용어: " + ", ".join(f"{t['k']} {t['n']}" for t in p["terms"]))
            return
        if o["ai_only"]:
            obj = Report.objects.filter(month=month).first()
            if not obj:
                raise CommandError(f"{month} 리포트가 아직 없습니다. --ai-only 없이 먼저 만드세요.")
        else:
            obj = report.generate(month)
            k = obj.data["keywords"]
            self.stdout.write(f"{month} 리포트 저장: 키워드 비교 사업 최근 {k['projects']}개 · 이전 {k['prev_projects']}개")
        if o["ai"] or o["ai_only"]:
            if not llm.available():
                raise CommandError("Ollama 가 꺼져 있어 AI 해설을 붙이지 못했습니다.")
            if report.add_ai(obj, o["model"]):
                ai = obj.data["ai"]
                self.stdout.write(f"AI 해설 ({ai['model']}, {ai['seconds']}초)")
                for key, label in (("summary", "요약"), ("add", "검토"), ("check", "점검")):
                    for line in ai[key]:
                        self.stdout.write(f"  {label}: {line}")
                for d in ai["dropped"]:
                    self.stdout.write(f"  버림 {llm.dropped_text(d)}")
            else:
                self.stdout.write("AI 해설을 만들지 못했습니다 (비교할 요구사항이 부족하거나 모델 출력이 형식에 맞지 않음).")
