"""
AI 에게 묻기 (/ask/) — 로컬 AI(Ollama)로 용어 질문에 답하고, 한 줄 요구를 제안요청서 문장으로 바꿈

용어 질문 (term_answer)
1. 질문에서 업계 동향 용어(HotTerm, 별칭 포함)를 찾음. 가장 긴 말 우선
2. 그 용어의 설명 · 최근 기사 · 유관기관 보고서 · 그 말이 나온 제안요청서 사업 수를 근거로 모음 (newstrend.term_page)
3. 근거만 보고 답하게 해서 한 글자씩 화면에 보냄 (Ollama stream)
4. 다 쓴 뒤 근거에 없는 숫자가 든 줄을 알려 줌 (작은 모델이 숫자를 지어내는 것을 막기 위해, llm.report_ai 와 같은 생각)
- 용어를 못 찾으면 그 사실을 먼저 알리고, 모델의 일반 지식으로만 답함 (틀릴 수 있다고 표시)

초안 문장은 기존 llm.write (비슷한 실제 요구사항 예시 + 문체 기준) 를 그대로 씀.

모델: settings.ASK_MODEL (기본 gemma4:e4b). 2026-12-17 시험에서 qwen2.5:7b 는 'RAG' 를 '역량 강화 과제'로 지어냈고
gemma4:e4b 는 맞게 설명함. gemma4 는 API 의 think=False 를 지킴 (생각 글 0자).
외부로 나가는 데이터는 없음 (Ollama 는 이 PC에서 실행).
"""
import json
import re
import time
import urllib.error
import urllib.request

from django.conf import settings

from . import glossary, hotterms, llm, newstrend

MAX_QUESTION = 300
CTX_ARTICLES = 5     # 근거로 줄 기사 수 (CPU 에서 근거 글 1천 토큰 ≈ 첫 글자까지 15초)
CTX_REPORTS = 3
ANSWER_TOKENS = 350

TERM_SYSTEM = """너는 공공기관 정보화사업 제안요청서(RFP)를 쓰는 담당자에게 IT 용어를 설명한다.
- '근거'에 있는 설명·기사·보고서 내용만 바탕으로 한국어로 답한다.
- 근거에 없는 숫자·기관명·사실은 쓰지 않는다. 근거로 답할 수 없는 부분은 '자료에 없음'이라고 쓴다.
- 3~6문장 또는 짧은 개조식으로, 질문에 바로 답한다. 제안요청서에 어떻게 쓰일 수 있는지 한 줄 덧붙여도 된다.
- 마크다운 제목(#)은 쓰지 않는다."""

GENERAL_SYSTEM = """너는 공공기관 정보화사업 제안요청서(RFP)를 쓰는 담당자에게 IT 용어를 설명한다.
이 질문에 맞는 자료가 우리 DB 에 없어서 너의 일반 지식으로 답한다. 확실하지 않으면 확실하지 않다고 쓴다.
한국어 3~5문장으로 답한다. 숫자·통계는 쓰지 않는다. 마크다운 제목(#)은 쓰지 않는다."""


# ---------------------------------------------------------------- 용어 찾기

def _all_terms() -> list[tuple]:
    """[(HotTerm 이름, [별칭])] — 제외하지 않은 업계 동향 용어 (기본 사전 별칭 포함)"""
    return [(t, al) for t, al, _c in hotterms.active_terms()]


def find_term(question: str):
    """질문에 나온 업계 동향 용어 (HotTerm). 여러 개면 가장 긴 별칭으로 걸린 것, 없으면 None"""
    from .models import HotTerm
    low = newstrend._low(question or "")
    best = None
    for name, al in _all_terms():
        m = glossary.Finder(al).search(low)
        if m and (best is None or (m[1] - m[0]) > best[0]):
            best = (m[1] - m[0], name)
    return HotTerm.objects.filter(name=best[1]).first() if best else None


# ---------------------------------------------------------------- 근거 모으기

RFP_ROWS_TTL = 3600


def _rfp_rows() -> list[dict]:
    """용어별로 나온 제안요청서 사업 (hotterms.find_in_rfps_cached). 1시간 안의 결과면 조금 낡아도 그대로 씀:
    나라장터 문서 내려받기가 도는 동안은 문서가 늘 때마다 원래 캐시 키가 바뀌어 질문마다 약 20초 다시 계산했음"""
    from django.core.cache import cache
    rows = cache.get("ask:rfp_rows")
    if rows is None:
        rows = hotterms.find_in_rfps_cached()
        cache.set("ask:rfp_rows", rows, RFP_ROWS_TTL)
    return rows


def context_for(h) -> tuple[str, dict]:
    """(모델에 줄 근거 글, 화면에 보일 출처) — 최근 6개월 자료"""
    p = newstrend.term_page(h, months=6, limit=CTX_ARTICLES, rfp_rows=_rfp_rows())
    lines = [f"용어: {h.name}"]
    if p["definition"]:
        lines.append(f"설명: {p['definition']}")
    lines.append(f"우리가 모은 제안요청서 중 이 말이 나온 사업 수: {p['rfp_n']}건")
    if p["rfp_projects"]:
        lines.append("그 사업 예: " + ", ".join(r["project"].name for r in p["rfp_projects"][:3]))
    if p["articles"]:
        lines.append("최근 기사:")
        lines += [f"- {a['title']} — {(a.get('desc') or '')[:150]}" for a in p["articles"]]
    reps = p["reports"][:CTX_REPORTS]
    if reps:
        lines.append("유관기관 보고서:")
        lines += [f"- [{r['publisher']}] {r['title']} — {(r.get('desc') or '')[:200]}" for r in reps]
    sources = {
        "term": h.name, "definition": p["definition"], "def_by": p["def_by"], "rfp_n": p["rfp_n"],
        "rfp_projects": [{"name": r["project"].name, "id": r["project"].id} for r in p["rfp_projects"][:3]],
        "articles": [{"title": a["title"], "link": a["link"], "press": a.get("press", ""), "day": str(a.get("day", ""))}
                     for a in p["articles"]],
        "reports": [{"title": r["title"], "link": r["link"], "publisher": r["publisher"], "day": r["day"]} for r in reps],
    }
    return "\n".join(lines), sources


# ---------------------------------------------------------------- Ollama 스트리밍

def stream_chat(messages: list[dict], model: str | None = None, num_predict: int = ANSWER_TOKENS,
                temperature: float = 0.2):
    """Ollama /api/chat stream=True → 글 조각을 차례로 돌려줌 (generator). 끝에 {'stats'} dict 하나"""
    if not settings.LLM_ENABLED:
        raise llm.OllamaError("로컬 AI 가 꺼져 있습니다 (LLM_ENABLED).")
    url = settings.OLLAMA_URL.rstrip("/") + "/api/chat"
    body = json.dumps({"model": model or settings.ASK_MODEL, "messages": messages, "stream": True, "think": False,
                       "keep_alive": settings.OLLAMA_KEEP_ALIVE,
                       "options": {"num_predict": num_predict, "temperature": temperature}}).encode("utf-8")
    req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            for line in r:
                if not line.strip():
                    continue
                d = json.loads(line)
                if d.get("error"):
                    raise llm.OllamaError(f"Ollama 오류: {d['error'][:300]}")
                piece = (d.get("message") or {}).get("content", "")
                if piece:
                    yield piece
                if d.get("done"):
                    yield {"stats": {"tokens": d.get("eval_count", 0),
                                     "seconds": round((d.get("total_duration") or 0) / 1e9, 1)}}
                    return
    except urllib.error.HTTPError as e:
        raise llm.OllamaError(f"Ollama 오류 {e.code}: {e.read().decode('utf-8', 'replace')[:300]}") from e
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise llm.OllamaError(f"Ollama 에 연결하지 못했습니다 ({url}): {e}") from e


def unsupported_lines(answer: str, context: str) -> list[str]:
    """근거·질문에 없는 숫자가 든 문장 (모델이 지어냈을 수 있음). 줄 앞 번호('1.', '2)')는 숫자로 치지 않음"""
    allowed = llm._nums(context)
    out = []
    for line in answer.splitlines():
        for s in re.split(r"(?<=[^\d\s][.!?])\s+", line):
            s = s.strip()
            if s and llm._nums(_ENUM.sub("", s)) - allowed:
                out.append(s)
    return out


_ENUM = re.compile(r"^\s*(?:\d{1,2}[.)]|[-*•])\s*")


# ---------------------------------------------------------------- 화면용 이벤트

def term_events(question: str, model: str | None = None):
    """용어 질문 → 이벤트 dict 들 (generator): meta → text… → check → done. 실패하면 error"""
    t0 = time.time()
    h = find_term(question)
    if h:
        ctx, sources = context_for(h)
        msgs = [{"role": "system", "content": TERM_SYSTEM},
                {"role": "user", "content": f"근거:\n{ctx}\n\n질문: {question}"}]
    else:
        ctx, sources = "", None
        msgs = [{"role": "system", "content": GENERAL_SYSTEM}, {"role": "user", "content": question}]
    yield {"meta": {"model": model or settings.ASK_MODEL, "term": h.name if h else "", "grounded": bool(h),
                    "sources": sources, "search_seconds": round(time.time() - t0, 1)}}
    parts, stats = [], {}
    for piece in stream_chat(msgs, model):
        if isinstance(piece, dict):
            stats = piece["stats"]
        else:
            parts.append(piece)
            yield {"text": piece}
    answer = "".join(parts)
    if h:
        bad = unsupported_lines(answer, ctx + " " + question)
        if bad:
            yield {"check": {"unsupported": bad[:5]}}
    yield {"done": {**stats, "total_seconds": round(time.time() - t0, 1)}}


def draft_events(text: str):
    """한 줄 요구 → 제안요청서 세부내용 문장 (llm.write, settings.LLM_MODEL). 이벤트: meta → draft → done"""
    from . import style
    t0 = time.time()
    yield {"meta": {"model": settings.LLM_MODEL, "mode": "draft"}}
    r = llm.write(text, style.get(), k=3)
    yield {"draft": {"sentence": r["sentence"], "fallback": r["fallback"], "ending_ok": r["ending_ok"],
                     "examples": [{"sentence": e["sentence"], "title": e["title"], "org": e["org"]}
                                  for e in r["examples"][:3]]}}
    yield {"done": {"total_seconds": round(time.time() - t0, 1)}}
