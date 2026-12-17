"""AI 에게 묻기 화면 (/ask/) — 용어 질문·초안 문장. 계산은 ask.py"""
import json

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

from . import ask, llm

EXAMPLES = {
    "term": ["RAG 가 뭐야? 제안요청서에 어떻게 쓰여?", "PQC 는 왜 요즘 많이 나와?", "AI 에이전트와 챗봇은 뭐가 달라?"],
    "draft": ["폰으로 결재 알림 가게", "개인정보는 화면에서 가려서 보여 주기", "엑셀로 목록 내려받기"],
}


@login_required
def ask_page(request):
    return render(request, "pipeline/ask.html", {"examples": EXAMPLES, "max_len": ask.MAX_QUESTION,
                                                 "ask_model": settings.ASK_MODEL, "draft_model": settings.LLM_MODEL})


@login_required
@require_POST
def ask_run(request):
    """질문 하나 → 한 줄에 JSON 하나 (application/x-ndjson): {"meta"} → {"text"}… / {"draft"} → {"check"}? → {"done"}.
    도중 실패는 {"error"}"""
    mode = request.POST.get("mode") if request.POST.get("mode") in ("term", "draft") else "term"
    q = (request.POST.get("q") or "").strip()
    if not q:
        return JsonResponse({"error": "질문을 적어 주세요."}, status=400)
    if len(q) > ask.MAX_QUESTION:
        return JsonResponse({"error": f"질문은 {ask.MAX_QUESTION}자까지 적을 수 있습니다."}, status=400)
    if not llm.available():
        return JsonResponse({"error": "로컬 AI(Ollama)가 꺼져 있습니다. Ollama 를 켠 뒤 다시 시도하세요."}, status=503)
    events = ask.term_events(q) if mode == "term" else ask.draft_events(q)

    def lines():
        try:
            for ev in events:
                yield json.dumps(ev, ensure_ascii=False, default=str) + "\n"
        except llm.OllamaError as e:
            yield json.dumps({"error": str(e)[:300]}, ensure_ascii=False) + "\n"

    resp = StreamingHttpResponse(lines(), content_type="application/x-ndjson; charset=utf-8")
    resp["Cache-Control"] = "no-store"
    resp["X-Accel-Buffering"] = "no"
    return resp
