"""로컬 AI(Ollama)로 제안요청서 세부내용 문장 쓰기 — 모아 둔 실제 문장을 예시로 보여 줌 (학습 없음)

    python manage.py llm_draft "결재 상신 시 모바일 알림 발송"
    python manage.py llm_draft "결재 올리면 폰으로 알림" --compare          # 처음 방식·규칙만·규칙+예시·규칙 기반 비교
    python manage.py llm_draft "..." --model qwen2.5:7b --k 8 --no-rerank
    python manage.py llm_draft "..." --field ERP                            # ERP 사업 요구사항만 예시로
"""
from django.core.management.base import BaseCommand, CommandError

from pipeline import drafting, llm, style


class Command(BaseCommand):
    help = "로컬 AI 로 제안요청서 세부내용 문장 쓰기 (실제 제안요청서 문장을 예시로)"

    def add_arguments(self, parser):
        parser.add_argument("text", help="쓰고 싶은 기능 (말로 써도 됨)")
        parser.add_argument("--model", help="Ollama 모델 (기본: settings.LLM_MODEL)")
        parser.add_argument("--k", type=int, default=5, help="예시 문장 수 (기본 5)")
        parser.add_argument("--no-rerank", action="store_true", help="임베딩으로 순위를 다시 매기지 않음 (2-gram 순위 그대로)")
        parser.add_argument("--compare", action="store_true",
                            help="처음 방식(규칙·예시 없음), 규칙만, 규칙 기반 변환과 함께 비교")
        parser.add_argument("--raw", action="store_true", help="모델이 낸 원래 출력도 표시")
        parser.add_argument("--field", help="이 분야 사업의 요구사항만 예시로 (예: ERP)")

    def handle(self, *args, **o):
        text, model = o["text"], o["model"]
        profile = style.get()
        w = self.stdout.write
        try:
            w(f"문체 기준: {profile.title} · 끝맺음 '{profile.ending}'")
            w(f"검색 구절: {llm.query_of(text)}")
            res = llm.write(text, profile, model, k=o["k"], use_rerank=not o["no_rerank"],
                            where={"field": o["field"]} if o["field"] else None)
            w(f"\n[예시 문장] {len(res['examples'])}개 · 찾는 데 {res['search_seconds']}초")
            for e in res["examples"]:
                w(f"  {e['score']:.2f}  {e['sentence']}")
                w(f"        └ {e.get('via', '')} · {e['name']} · {e['title'][:40]}")
            w(f"\n[말투 예시] 문체 기준 제안요청서에서 {len(res['tone'])}개")
            for e in res["tone"]:
                w(f"  {e['sentence']}")
            if o["compare"]:
                base = llm.write_baseline(text, model)
                self._show("처음 방식 (규칙·예시 없음)", base, o["raw"])
                rules = llm.write(text, profile, model, use_examples=False, use_tone=False)
                self._show("규칙만 (예시 없음)", rules, o["raw"])
            self._show("규칙 + 실제 문장 예시", res, o["raw"])
        except llm.OllamaError as e:
            raise CommandError(str(e))
        if o["compare"]:
            w("\n[규칙 기반 변환 (AI 없음)]")
            for row in drafting.convert(text, profile):
                w(f"  {row['sentence']}" + ("" if row["ok"] else "  (규칙에 맞지 않아 그대로 둠)"))

    def _show(self, label, res, raw):
        mark = "" if res["ending_ok"] else "  ⚠ 기준 문서 끝맺음이 아님"
        if res.get("fallback"):
            mark += "  (AI 문장이 끝맺음에 맞지 않아 규칙 기반 문장으로 바꿈)"
        elif res.get("fixed"):
            mark += "  (끝맺음·단어를 기준 문서에 맞춰 고침)"
        self.stdout.write(f"\n[{label}] {res['seconds']}초")
        self.stdout.write(f"  {res['sentence']}{mark}")
        if raw and res["raw"].strip() != res["sentence"]:
            self.stdout.write("  (원래 출력) " + res["raw"].strip().replace("\n", "\n              "))
