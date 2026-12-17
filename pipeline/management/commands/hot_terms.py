"""업계 동향 용어 가져오기 + 제안요청서에서 찾기

    python manage.py hot_terms                # IT 뉴스를 모아 저장(fetch_news)하고, 최근 30일 기사에서 용어를 뽑아 DB에 반영
    python manage.py hot_terms --no-fetch     # 기사는 새로 받지 않고 저장된 기사로만
    python manage.py hot_terms --dry-run      # 용어는 저장하지 않고 후보만 보기 (기사는 저장)
    python manage.py hot_terms --report [--csv]   # 업계 동향 용어가 나온 제안요청서·사업 (--csv: 05_산출물/업계동향용어_제안요청서.csv)
    python manage.py hot_terms --define [--limit 20]   # 설명이 없는 용어에 로컬 AI 가 기사로 설명 초안을 씀 (Ollama 필요, 'AI 초안' 표시)
잡음 용어는 관리자 화면 '업계 동향 용어'에서 상태를 '제외'로 바꿉니다.
"""
import csv

from django.conf import settings
from django.core.management.base import BaseCommand

from ... import articles, hotterms


class Command(BaseCommand):
    help = "IT 뉴스에서 업계 동향 용어를 뽑고, 제안요청서에 나오는지 보여 줌"

    def add_arguments(self, parser):
        parser.add_argument("--min-articles", type=int, default=hotterms.MIN_ARTICLES, help="용어로 올릴 최소 기사 수")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--no-fetch", action="store_true", help="기사를 새로 받지 않음")
        parser.add_argument("--no-google", action="store_true", help="기사를 받을 때 Google 뉴스 검색은 하지 않음")
        parser.add_argument("--days", type=int, default=30, help="용어를 뽑을 최근 기사 일수 (기본 30)")
        parser.add_argument("--report", action="store_true", help="수집하지 않고 제안요청서 매칭 결과만 출력")
        parser.add_argument("--csv", action="store_true", help="--report 결과를 CSV로도 저장")
        parser.add_argument("--define", action="store_true", help="설명 없는 용어에 로컬 AI 설명 초안 쓰기")
        parser.add_argument("--limit", type=int, default=20, help="--define 때 최대 용어 수")
        parser.add_argument("--model", default=None,
                            help="--define 때 쓸 로컬 AI 모델 (기본 settings.ASK_MODEL: qwen2.5:7b 는 용어 뜻을 지어내는 일이 있어 gemma4)")

    def handle(self, *a, **o):
        if o["report"]:
            return self.report(o["csv"])
        if o["define"]:
            return self.define(o["limit"], o["model"] or settings.ASK_MODEL)
        if not o["no_fetch"]:
            r = articles.collect(google=not o["no_google"], log=lambda n, e: self.stderr.write(f"[{n}] 받지 못함: {e}"))
            self.stdout.write(f"기사 받음: 피드 {r['feeds']:,}건 · Google 뉴스 {r['google']:,}건 → 새로 저장 {r['new']:,}건 · 유관기관 보고서 새로 {r.get('reports', 0):,}건")
        items = articles.recent(o["days"])
        if not items:
            self.stderr.write(self.style.ERROR("저장된 기사가 없습니다."))
            return
        rows = hotterms.rank(items, o["min_articles"])
        self.stdout.write(f"최근 {o['days']}일 기사 {len(items):,}건 → 용어 {len(rows)}개")
        for name, n, day in rows[:30]:
            self.stdout.write(f"  {name:<16}{n:>4}건  {day or ''}")
        if not o["dry_run"]:
            new, upd = hotterms.save(rows)
            self.stdout.write(self.style.SUCCESS(f"저장: 새 용어 {new}, 갱신 {upd}"))

    def report(self, to_csv):
        res = hotterms.find_in_rfps()
        if not res:
            self.stdout.write("업계 동향 용어가 없습니다. 먼저 `hot_terms` 로 가져오세요.")
            return
        for r in res:
            self.stdout.write(f"{r['term']:<16}{r['n_projects']:>4}개 사업")
        if to_csv:
            out = settings.BASE_DIR / "05_산출물" / "업계동향용어_제안요청서.csv"
            out.parent.mkdir(parents=True, exist_ok=True)
            with open(out, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["용어", "사업", "발주기관", "파일", "문맥"])
                for r in res:
                    for p in r["projects"]:
                        pr = p["project"]
                        w.writerow([r["term"], pr.name, pr.demand_org or pr.org, p["file"], p["snippet"]])
            self.stdout.write(self.style.SUCCESS(f"저장: {out}"))

    def define(self, limit, model=None):
        from ... import llm, newstrend, termdefs
        from ...models import HotTerm
        if not llm.available():
            self.stderr.write(self.style.ERROR("로컬 AI(Ollama)가 꺼져 있습니다."))
            return
        todo = [h for h in HotTerm.objects.exclude(status=HotTerm.Status.IGNORED).filter(definition="")
                if not termdefs.builtin(h.name) and not hotterms.is_noise_term(h)][:limit]   # 숨기는 용어(MBC 등)는 설명을 만들지 않음
        for h in todo:
            text = newstrend.define_ai(h, model)
            if text:
                h.definition, h.definition_by = text, "ai"
                h.save(update_fields=["definition", "definition_by", "updated"])
            self.stdout.write(f"  {h.name:<14} {text or '(기사 없음 — 건너뜀)'}")
        self.stdout.write(self.style.SUCCESS(f"설명 초안 {sum(1 for h in todo if h.definition)}개"))
