"""요구사항 의미 검색 색인 만들기 (로컬 Ollama bge-m3, vectors.sqlite3) — 이어서 할 수 있음

    python manage.py embed_requirements              # 아직 색인에 없는 요구사항 전부 (처음엔 이 PC에서 2시간쯤)
    python manage.py embed_requirements --limit 500  # 일부만 (시험·매일 수집용)
    python manage.py embed_requirements --check      # 넣을 것·지울 것 개수만

중간에 멈춰도 다음 실행이 이어서 넣는다. 다시 읽기로 없어진 요구사항은 색인에서도 지운다.
Ollama 가 꺼져 있으면 아무것도 하지 않고 끝낸다 (매일 수집이 실패로 남지 않게).
"""
import time

from django.core.management.base import BaseCommand, CommandError

from pipeline import llm, vectors


class Command(BaseCommand):
    help = "요구사항 의미 검색 색인 만들기"

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=0, help="이번에 넣을 최대 개수 (0=전부)")
        parser.add_argument("--batch", type=int, default=64, help="한 번에 임베딩할 개수 (기본 64)")
        parser.add_argument("--check", action="store_true", help="개수만 보고 넣지 않음")

    def handle(self, *args, **o):
        w = self.stdout.write
        new, stale = vectors.plan()
        w(f"색인 {vectors.count():,}개 · 새로 넣을 것 {len(new):,}개 · 지울 것 {len(stale):,}개")
        if o["check"]:
            return
        if stale:
            vectors.delete(stale)
        if not new:
            return
        if not llm.available():
            w("Ollama 가 꺼져 있어 건너뜀")
            return
        todo = new[: o["limit"]] if o["limit"] else new
        qs = vectors.wanted_queryset().select_related("project", "document__notice").defer(
            "document__text", "document__notice__raw")
        t0, done = time.time(), 0
        try:
            for i in range(0, len(todo), o["batch"]):
                reqs = list(qs.filter(pk__in=todo[i:i + o["batch"]]))
                reqs = [r for r in reqs if vectors.text_of(r)]
                if reqs:
                    vectors.add(reqs, llm.embed([vectors.text_of(r) for r in reqs]))
                done += len(reqs)
                if (i // o["batch"]) % 20 == 0 or done >= len(todo):
                    rate = done / max(time.time() - t0, 0.1)
                    left = (len(todo) - done) / rate / 60 if rate else 0
                    w(f"  {done:,}/{len(todo):,} · 분당 {rate * 60:,.0f}개 · 남은 시간 약 {left:,.0f}분")
        except llm.OllamaError as e:
            raise CommandError(f"{done:,}개 넣은 뒤 멈춤 (다시 실행하면 이어서 넣음): {e}")
        w(f"색인 {vectors.count():,}개 ({time.time() - t0:,.0f}초)")
