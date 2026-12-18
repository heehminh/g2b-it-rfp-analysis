"""
로컬 AI(Ollama)로 제안요청서 세부내용 문장 쓰기와 월간 리포트 해설 — 모아 둔 실제 제안요청서를 예시로 보여 주고 쓰게 함 (학습 없음)

초안 문장 (write)
1. 내용 예시 찾기: 입력을 제안요청서 말로 정리(drafting.normalize)한 뒤
   - 색인(vectors)이 있으면 뜻이 비슷한 요구사항을 찾고, 없거나 모자라면 문자 2-gram(style.similar_requirements)으로 채움
   - 찾은 요구사항의 세부내용 문장을 임베딩(bge-m3)해 입력과 뜻이 가까운 순으로 다시 정렬
2. 말투 예시 찾기: 문체 기준 제안요청서(settings.STYLE_REF)에서 비슷한 문장 (style.similar)
3. 쓰기: 끝맺음·자기 지칭·단어 선택 규칙 + 두 예시를 주고 로컬 모델(qwen)이 한 문장을 씀
4. 말투 맞추기: 모델 출력을 기준 제안요청서의 끝맺음·단어로 고침(drafting.styled).
   그래도 제안요청서 끝맺음이 아니면 규칙 기반 변환(drafting.convert) 결과를 씀

리포트 해설 (report_ai)
- 계산은 report.py 가 하고, 모델은 계산된 숫자를 개조식 문장으로 풀어 씀
- 입력에 없는 숫자가 들어간 줄은 버림 (작은 모델이 숫자를 지어내는 것을 막음)

외부로 나가는 데이터는 없음 (Ollama 는 이 PC에서 실행, settings.OLLAMA_URL). 테스트 중에는 부르지 않음 (settings.LLM_ENABLED).
"""
import json
import math
import re
import time
import urllib.error
import urllib.request

from django.conf import settings
from django.utils import timezone

from . import drafting, style


class OllamaError(Exception):
    pass


# ---------------------------------------------------------------- Ollama 호출

def _post(path: str, payload: dict, timeout: int = 600) -> dict:
    if not settings.LLM_ENABLED:
        raise OllamaError("로컬 AI 가 꺼져 있습니다 (LLM_ENABLED).")
    url = settings.OLLAMA_URL.rstrip("/") + path
    req = urllib.request.Request(url, json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        raise OllamaError(f"Ollama 오류 {e.code}: {body}") from e
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise OllamaError(f"Ollama 에 연결하지 못했습니다 ({url}). Ollama 가 실행 중인지 확인하세요: {e}") from e


_AVAILABLE = {"at": 0.0, "ok": False}


def available(max_age: float = 60) -> bool:
    """Ollama 가 켜져 있는지 (2초 안에 응답, 1분 동안 기억). 꺼져 있으면 AI 단계는 건너뜀"""
    if not settings.LLM_ENABLED:
        return False
    if time.time() - _AVAILABLE["at"] < max_age:
        return _AVAILABLE["ok"]
    try:
        with urllib.request.urlopen(settings.OLLAMA_URL.rstrip("/") + "/api/tags", timeout=2) as r:
            ok = r.status == 200
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
        ok = False
    _AVAILABLE.update(at=time.time(), ok=ok)
    return ok


def embed(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    return _post("/api/embed", {"model": settings.EMBED_MODEL, "input": texts,
                                "keep_alive": settings.OLLAMA_KEEP_ALIVE})["embeddings"]


def chat(messages: list[dict], model: str | None = None, temperature: float | None = 0.2,
         num_predict: int = 200) -> str:
    """temperature=None 이면 모델 기본값"""
    options = {"num_predict": num_predict}
    if temperature is not None:
        options["temperature"] = temperature
    r = _post("/api/chat", {
        "model": model or settings.LLM_MODEL,
        "messages": messages,
        "stream": False,
        "think": False,  # qwen3 생각 과정 끄기 (CPU 에서 몇 배 느려짐). 생각 기능이 없는 모델은 무시함
        "keep_alive": settings.OLLAMA_KEEP_ALIVE,
        "options": options,
    })
    return r.get("message", {}).get("content", "")


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


# ---------------------------------------------------------------- 1. 내용 예시 찾기

def query_of(text: str) -> str:
    """말로 쓴 입력 → 검색용 구절 ('폰으로 알림 가게' → '모바일로 알림 발송')"""
    units = drafting.split_units(text) or [text.strip()]
    return " ".join(drafting.normalize(u)[0] for u in units)


def _sentences(reqs: list[dict], seen: set, limit: int) -> list[dict]:
    out = []
    for r in reqs:
        for s in style.sentences_of(r["detail"]):
            if s in seen:
                continue
            seen.add(s)
            out.append({"sentence": s, "name": r["name"], "title": r["title"], "org": r["org"],
                        "req_id": r.get("req_id", ""), "lex": r["score"], "via": r["via"]})
            if len(out) >= limit:
                return out
    return out


def semantic_requirements(qvec: list[float], k: int = 10, where: dict | None = None) -> list[dict]:
    """색인(vectors)에서 뜻이 비슷한 요구사항 (세부내용 포함). 색인이 없으면 []"""
    from . import vectors
    from .models import Requirement

    hits = vectors.search(qvec, k, where)
    details = dict(Requirement.objects.filter(pk__in=[h["pk"] for h in hits]).values_list("pk", "detail"))
    return [{"req_id": h["req_id"], "name": h["name"], "title": h["title"], "org": h["org"], "score": h["score"],
             "detail": details.get(h["pk"], ""), "via": "의미"} for h in hits if details.get(h["pk"], "").strip()]


def candidates(query: str, profile: style.Profile, n_reqs: int = 10, limit: int = 30,
               qvec: list[float] | None = None, where: dict | None = None) -> list[dict]:
    """비슷한 실제 요구사항의 세부내용 문장 (중복 제거, 최대 limit 개). 의미 검색 → 2-gram 순서로 채움"""
    reqs = semantic_requirements(qvec, n_reqs, where) if qvec else []
    if len(reqs) < n_reqs:
        lex = style.similar_requirements(profile, query, k=n_reqs, min_score=0.2)
        names = {(r["name"], r["detail"][:80]) for r in reqs}
        reqs += [{**r, "via": "글자"} for r in lex if (r["name"], r["detail"][:80]) not in names][: n_reqs - len(reqs)]
    return _sentences(reqs, set(), limit)


def rerank(query: str, cands: list[dict], qvec: list[float] | None = None) -> list[dict]:
    """임베딩 코사인 유사도 순 (각 항목에 score 추가)"""
    if not cands:
        return []
    if qvec is None:
        vecs = embed([query] + [c["sentence"] for c in cands])
        qvec, vecs = vecs[0], vecs[1:]
    else:
        vecs = embed([c["sentence"] for c in cands])
    for c, v in zip(cands, vecs):
        c["score"] = round(_cosine(qvec, v), 3)
    return sorted(cands, key=lambda c: -c["score"])


FAST_REQS = 12     # 빠른 길: 의미 검색으로 찾을 요구사항 수 (세부내용이 빈 요구사항이 많아 넉넉히)
FAST_PER_REQ = 2   # 빠른 길: 요구사항 하나에서 가져올 문장 수


def fast_examples(qvec: list[float], k: int = 5, where: dict | None = None) -> list[dict]:
    """색인 순위를 그대로 씀: 비슷한 요구사항 순서대로 문장을 FAST_PER_REQ 개씩 (문장 임베딩 없음 — 후보 30개를
    다시 임베딩하던 것이 예시 찾기 시간의 대부분이었음)"""
    reqs = semantic_requirements(qvec, FAST_REQS, where)
    out, seen = [], set()
    for r in reqs:
        n = 0
        for s in style.sentences_of(r["detail"]):
            if s in seen or n >= FAST_PER_REQ:
                continue
            seen.add(s)
            n += 1
            out.append({"sentence": s, "name": r["name"], "title": r["title"], "org": r["org"],
                        "req_id": r.get("req_id", ""), "lex": r["score"], "score": r["score"], "via": "의미"})
    return out[:k]


def examples(text: str, profile: style.Profile | None = None, k: int = 5, use_rerank: bool = True,
             where: dict | None = None, fast: bool = True, qvec: list[float] | None = None) -> list[dict]:
    """fast=True: 색인이 있으면 색인 순위 그대로 (빠름, 못 찾으면 예시 없이).
    색인이 없을 때만 글자 검색 + 후보 문장 임베딩 (느림: 글자 검색 색인을 처음 만들 때 20초쯤)"""
    from . import vectors

    profile = profile or style.get()
    query = query_of(text)
    if use_rerank and qvec is None:
        qvec = embed([query])[0]
    if fast and qvec is not None and vectors.count():
        return fast_examples(qvec, k, where)
    cands = candidates(query, profile, qvec=qvec, where=where)
    if use_rerank:
        cands = rerank(query, cands, qvec)
    else:
        for c in cands:
            c["score"] = c["lex"]
    return cands[:k]


# ---------------------------------------------------------------- 2. 말투 예시 (문체 기준 제안요청서)

def tone_examples(text: str, profile: style.Profile, k: int = 3) -> list[dict]:
    """문체 기준 제안요청서에서 비슷한 문장. 비슷한 것이 없으면 그 문서에서 끝맺음이 기준과 같은 문장 아무거나"""
    if not profile.pool:
        return []
    out = [s for s in style.similar(profile, query_of(text), k=k, min_score=0.1)
           if style.ending_of(s["sentence"]) == profile.ending]
    if len(out) < k:
        have = {s["sentence"] for s in out}
        for s, rid, name, title in profile.pool.sent.sentences:
            if s not in have and 20 <= len(s) <= 90 and style.ending_of(s) == profile.ending:
                out.append({"sentence": s, "req_id": rid, "name": name, "title": title, "score": 0.0})
                if len(out) >= k:
                    break
    return out[:k]


# ---------------------------------------------------------------- 3. 쓰기

# 규칙 속 예시는 '○○' 처럼 내용이 없게: 짧은 입력이면 작은 모델이 예시 문장을 그대로 베끼는 일이 있었음
ENDING_EXAMPLE = {
    "하여야 함": "~하여야 함 (예: ○○을 조회하여야 함)",
    "해야 함": "~해야 함 (예: ○○을 조회해야 함)",
    "할 것": "~할 것 (예: ○○을 조회할 것)",
    "하여야 한다": "~하여야 한다 (예: ○○을 조회하여야 한다)",
    "명사형": "명사로 끝냄 (예: ○○ 조회 기능 제공)",
}

SYSTEM = """너는 공공기관 정보화사업 제안요청서의 '요구사항 세부내용'을 쓰는 담당자다.
사용자가 말한 기능을 제안요청서 세부내용 문장 한 줄로 바꾼다.

규칙:
- 문장 하나만 출력한다. 설명, 따옴표, 글머리 기호, 번호를 붙이지 않는다.
- 끝맺음은 {ending}으로 한다.
- 발주하는 쪽은 '{self_term}'(이)라고 부른다.{prefer}
- '요청드립니다', '~합니다', '~하고자 합니다', '기대합니다' 같은 편지·제안서 말투를 쓰지 않는다.
- 도입 목적이나 효과(효율성 향상, 신속한 처리 등)를 덧붙이지 않는다. 시스템이 해야 할 기능만 쓴다.
- 사용자가 말하지 않은 수치, 기간, 조건을 지어내지 않는다.
- '폰', '내려받기' 같은 일상어는 '모바일', '다운로드' 같은 제안요청서 용어로 바꾼다. '정리한 구절'이 있으면 그 용어를 쓴다.
- 주어가 기능이면 '~되어야 함', 시스템이 하는 일이면 '~하여야 함'으로 문법에 맞게 쓴다 (예: ○○이 조회되어야 함, ○○을 조회하여야 함).
- 사용자가 말한 기능의 낱말(대상·동작)을 반드시 살려서 쓴다. 조건('~하면', '~시')만 쓰고 끝내지 말고, 하려는 동작(내보내기·다운로드·조회 등)으로 문장을 맺는다."""

TONE_NOTE = "\n- '말투 예시'는 우리가 기준으로 삼은 제안요청서의 실제 문장이다. 끝맺음, 단어 선택, 문장 길이를 이 예시에 맞춘다."
EXAMPLES_NOTE = "\n- '내용 예시'는 다른 기관 제안요청서에 실제로 있는 비슷한 기능의 문장이다. 용어 선택을 참고하되 내용을 그대로 베끼지 않는다."


def build_messages(text: str, exs: list[dict], ending: str, profile: style.Profile | None = None,
                   tone: list[dict] | None = None) -> list[dict]:
    profile = profile or style.DEFAULT
    prefer = "".join(f"\n- '{a}' 대신 '{b}'(이)라고 쓴다." for a, b in profile.prefer.items())
    system = SYSTEM.format(ending=ENDING_EXAMPLE.get(ending, ENDING_EXAMPLE["하여야 함"]),
                           self_term=profile.self_term, prefer=prefer)
    parts = []
    if tone:  # 말투 예시는 system 에: 여러 줄을 차례로 쓸 때 앞부분이 같아 Ollama 가 이어 씀(프롬프트 캐시)
        system += TONE_NOTE + "\n\n말투 예시:\n" + "\n".join(f"- {e['sentence']}" for e in tone)
    if exs:
        system += EXAMPLES_NOTE
        parts.append("내용 예시:\n" + "\n".join(f"- {e['sentence']}" for e in exs))
    parts.append(f"기능: {text.strip()}")
    query = query_of(text)
    if query and query != text.strip():
        parts[-1] += f"\n정리한 구절: {query}"
    return [{"role": "system", "content": system}, {"role": "user", "content": "\n\n".join(parts)}]


def baseline_messages(text: str) -> list[dict]:
    """처음 해 본 방식 그대로 (규칙·예시 없이 한 줄 부탁)"""
    return [{"role": "user", "content": f"{text.strip()} 기능을 제안요청서 문체로 한 문장 써줘"}]


def clean(output: str) -> str:
    """모델 출력 → 문장 한 줄 (생각 과정, 머리말, 글머리, 따옴표 제거)"""
    t = re.sub(r"<think>.*?</think>", "", output or "", flags=re.S)
    t = re.sub(r"^.*?</think>", "", t, flags=re.S)  # 여는 태그 없이 닫는 태그만 온 경우
    for line in t.splitlines():
        line = line.strip()
        if not line:
            continue
        line = re.sub(r"^(세부\s*내용|문장|답|결과|출력)\s*[:：]\s*", "", line)
        line = re.sub(r"^([-*·•○◦❍■￮]|\d+[.)])\s*", "", line)
        line = line.strip().strip("\"'“”‘’`").strip()
        if line and not re.search(r"[가-힣]", line):
            return ""  # 한글이 없는 출력(영어로 쓴 생각 과정 등)은 문장으로 보지 않음
        if line:
            return line.rstrip(".")
    return ""


# 모델이 다른 제안요청서 끝맺음으로 쓴 것 → 기준형('~하여야 함')으로 모은 뒤 drafting.styled 로 기준 문서 끝맺음에 맞춤
_TO_BASE = [
    (re.compile(r"(?:해야|하여야)\s?(?:함|한다|합니다)$"), "하여야 함"),
    (re.compile(r"할 수 있어야\s?(?:한다|합니다)$"), "할 수 있어야 함"),
    (re.compile(r"(?:되어야|돼야)\s?(?:함|한다|합니다)$"), "되어야 함"),
    (re.compile(r"있어야\s?(?:한다|합니다)$"), "있어야 함"),
    (re.compile(r"할 수 있을 것$"), "할 수 있어야 함"),
    (re.compile(r"할 것$"), "하여야 함"),
    (re.compile(r"합니다$"), "하여야 함"),
]


# 'N이/가 V하여야 함' 에서 N 이 하는 쪽(사람·시스템)이 아니면 받는 쪽이므로 '되어야 함' ('알림이 발송하여야 함' → '알림이 발송되어야 함')
_AGENTS = {"시스템", "사용자", "관리자", "담당자", "수행사", "제안사", "사업자", "발주기관", "운영자", "결재자", "신청자", "작성자"}
_SUBJ_ACTIVE = re.compile(r"(?P<n>\S+?)(?:이|가) (?P<v>[가-힣]{2,}?)하여야 함$")


def fix_voice(s: str) -> str:
    m = _SUBJ_ACTIVE.search(s)
    if m and m.group("n") not in _AGENTS and not m.group("n").endswith(tuple(_AGENTS)):
        return s[:m.start("v")] + m.group("v") + "되어야 함"
    return s


# 입력에 없던 군더더기 머리말 ('발주기관이 요구하는 회의록 …')
_FILLER = re.compile(r"^(?:발주기관|사용자|고객|기관)(?:이|가|에서) (?:요구하는|원하는|필요로 하는|요청한)\s+")


def fit_tone(sentence: str, profile: style.Profile) -> str:
    """끝맺음·자기 지칭·단어를 문체 기준 제안요청서에 맞춤"""
    s = sentence.strip().rstrip(".")
    for pat, rep in _TO_BASE:
        if pat.search(s):
            s = pat.sub(rep, s)
            break
    s = fix_voice(s)
    s = _FILLER.sub("", s)
    return drafting.styled(s, profile)  # '발주기관' → 기준 문서의 자기 지칭, 연동 → 연계 등도 여기서


_KEY_STOP = {"기능", "시", "등", "및", "경우", "때", "가능", "관련", "통해", "자동", "자동으로"}
_KEY_JOSA = re.compile(r"(으로|에서|에게|까지|부터|해서|하여|하고|하는|되는|되면|하면|이랑|랑|은|는|이|가|을|를|에|와|과|로|의|도|만)$")
_SYN = {a: b for x, y in style.SYNONYMS for a, b in ((x, y), (y, x))}
# 일상어 → 제안요청서 용어 (앞 두 글자 기준): AI 가 바르게 바꿔 쓴 것을 '빠뜨림'으로 보지 않게
_SYN.update({"내려": "다운", "받기": "다운", "올려": "업로", "올리": "업로", "보여": "표시", "넘어": "전송", "넘겨": "전송"})
# 문법이 깨진 끝맺음: '내보내되어야 함', '하되어야 함' 처럼 동사 줄기에 '되어야'를 붙인 것
_BROKEN = re.compile(r"(내|하|되|주|보|가|오|우|르)되어야\s?함$")
# 끝맺음이 문장 중간에 들어간 것: '메타데이터가 생성되어야 함 및 양식이 제공되어야 함으로써 …'
_MID_ENDING = re.compile(r"(?:하여야|되어야|해야|돼야)\s?함\S*\s+\S")


def key_words(text: str) -> list[str]:
    """입력의 핵심 낱말 (정리한 구절에서 조사를 떼고 '기능'·'시' 같은 말은 뺌)"""
    out = []
    for w in re.findall(r"[A-Za-z0-9]+|[가-힣]{2,}", query_of(text)):
        if re.match(r"[가-힣]", w) and len(w) > 2:
            w = _KEY_JOSA.sub("", w)
        if len(w) >= 2 and w not in _KEY_STOP:
            out.append(w)
    return out


def on_topic(sentence: str, text: str) -> bool:
    """AI 문장이 입력 내용을 지켰는지.
    - 핵심 낱말이 3분의 1 넘게 빠지면 버림 (예: '회의록 완성되면 pdf로 내보내기' → '회의록이 완성되어야 함':
      조건만 쓰고 정작 하려는 일(pdf 내보내기)을 빠뜨림 / 규칙 속 예시를 베낀 엉뚱한 문장)
    - 한글 낱말은 앞 두 글자만 같아도 인정 (내보내기 ↔ 내보내), 연동↔연계·표출↔표시는 같은 말로 봄
    - '내보내되어야 함' 처럼 문법이 깨진 끝맺음도 버림"""
    if not sentence or _BROKEN.search(sentence) or _MID_ENDING.search(sentence):
        return False
    keys, low = key_words(text), sentence.lower()

    def hit(k):
        return k.lower() in low or (re.match(r"[가-힣]", k) and (k[:2] in low or _SYN.get(k[:2], "\0") in low))
    miss = [k for k in keys if not hit(k)]
    return len(miss) <= len(keys) // 3


def _fallback(text: str, profile: style.Profile) -> str:
    rows = drafting.convert(text, profile)
    return " ".join(r["sentence"] for r in rows if r["sentence"]).strip()


def write(text: str, profile: style.Profile | None = None, model: str | None = None, k: int = 5,
          use_examples: bool = True, use_rerank: bool = True, use_tone: bool = True,
          where: dict | None = None) -> dict:
    """{sentence, raw, examples, tone, ending, ending_ok, fixed, fallback, search_seconds, seconds}"""
    profile = profile or style.get()
    t0 = time.time()
    exs = examples(text, profile, k, use_rerank, where) if use_examples else []
    tone = tone_examples(text, profile) if use_tone else []
    t1 = time.time()
    raw = chat(build_messages(text, exs, profile.ending, profile, tone), model)
    first = clean(raw)
    sentence = fit_tone(first, profile) if on_topic(first, text) else ""
    fallback = False
    if style.ending_of(sentence) != profile.ending:
        rule = _fallback(text, profile)
        if rule and style.ending_of(rule) == profile.ending:
            sentence, fallback = rule, True
    got = style.ending_of(sentence)
    return {"sentence": sentence, "raw": raw, "examples": exs, "tone": tone, "ending": got,
            "ending_ok": got == profile.ending, "fixed": sentence != first and not fallback, "fallback": fallback,
            "search_seconds": round(t1 - t0, 1), "seconds": round(time.time() - t1, 1)}


def _judge(unit: str, out_text: str, profile: style.Profile) -> tuple[str, str]:
    """(맞춘 AI 문장, 버린 까닭) — 까닭: '' 통과 / 'content' 내용·문법 / 'tone' 끝맺음"""
    first = clean(out_text)
    if not first or not on_topic(first, unit):
        return "", "content"
    sentence = fit_tone(first, profile)
    if style.ending_of(sentence) != profile.ending:
        return sentence, "tone"
    return sentence, ""


def _row(i: int, unit: str, out_text: str, profile: style.Profile, exs: list[dict]) -> dict:
    sentence, reason = _judge(unit, out_text, profile)
    fallback = False
    if reason:
        rule = _fallback(unit, profile)
        if rule and style.ending_of(rule) == profile.ending:
            sentence, fallback = rule, True
    ex = exs[0] if exs else None
    return {"i": i, "original": unit, "sentence": sentence, "ok": style.ending_of(sentence) == profile.ending,
            "fallback": fallback, "reason": reason if fallback else "",
            "example": {"sentence": ex["sentence"], "title": ex["title"], "org": ex["org"]} if ex else None}


def write_many(units: list[str], profile: style.Profile | None = None, model: str | None = None, k: int = 3):
    """여러 줄을 차례로 쓰고 한 줄이 끝날 때마다 결과를 돌려줌 (generator, 화면에 바로 표시).
    - 입력 임베딩은 한 번에, 예시는 색인 순위 그대로 (fast_examples, 줄마다 0.3초)
    - 말투 예시는 모든 줄에 같은 것을 system 에 둠 → 두 번째 줄부터 Ollama 가 프롬프트 앞부분을 다시 읽지 않음
    - 한 번 호출로 모든 줄을 쓰게 해 봤으나(번호 붙여 출력) qwen2.5:7b 가 첫 줄만 쓰고 멈추는 일이 잦아 줄마다 호출함"""
    profile = profile or style.get()
    units = [u.strip() for u in units if u.strip()]
    if not units:
        return
    vecs = embed([query_of(u) for u in units])
    tone = tone_examples(" ".join(units), profile)
    for i, (u, v) in enumerate(zip(units, vecs), 1):
        exs = examples(u, profile, k=k, qvec=v)
        msgs = build_messages(u, exs, profile.ending, profile, tone)
        raw = chat(msgs, model, num_predict=120)
        if _judge(u, raw, profile)[1] == "content":
            # 내용을 빠뜨렸거나 문법이 깨진 문장은 한 번 더 써 봄 (조금 다르게 쓰도록 온도를 올림)
            raw = chat(msgs, model, temperature=0.6, num_predict=120)
        yield _row(i, u, raw, profile, exs)


def write_baseline(text: str, model: str | None = None) -> dict:
    t0 = time.time()
    raw = chat(baseline_messages(text), model, temperature=None, num_predict=300)
    sentence = clean(raw)
    got = style.ending_of(sentence)
    return {"sentence": sentence, "raw": raw, "ending": got, "ending_ok": bool(got),
            "seconds": round(time.time() - t0, 1)}


# ---------------------------------------------------------------- 리포트 해설

REPORT_SYSTEM = """너는 공공기관 정보화사업 제안요청서(RFP)를 쓰는 발주 담당자에게 월간 동향을 보고하는 담당자다.
아래 '집계'는 다른 기관 제안요청서의 요구사항 명칭을 세어 계산한 결과다 (요구사항 묶음 또는 키워드).
집계는 [늘어난 것]과 [줄어든 것] 두 묶음으로 나뉘어 있다. 늘어남·줄어듦은 사업 수가 아니라 '비중'으로 판단한 것이다.

출력 형식 (각 줄은 아래 머리말 중 하나로 시작한다. 다른 줄은 쓰지 않는다):
요약: (이번 달 동향 한 줄) — 3~4줄
검토: (내 RFP에 넣을지 검토할 요구사항 한 줄) — 2~3줄. 반드시 [늘어난 것]의 키워드만 쓴다
점검: (내 RFP에 아직 있다면 낡았는지 확인할 요구사항 한 줄) — 1~2줄. 반드시 [줄어든 것]의 키워드만 쓴다

규칙:
- 공문서·제안요청서 개조식으로 쓴다. 끝맺음은 '~함', '~임', '~됨', '~필요' 같은 명사형으로 하고 '~합니다', '~입니다'를 쓰지 않는다.
- [줄어든 것]의 키워드를 '늘어남'·'반영 검토'로 쓰지 않는다. [늘어난 것]의 키워드를 '줄어듦'·'점검'으로 쓰지 않는다.
- '비교' 줄의 기관·사업 수는 분석한 표본의 크기다. 기관 수·사업 수·사업 규모가 늘었다·줄었다고 쓰지 않는다.
- 집계에 없는 해석('~로 전환되는 경향', '구체화 추세', '범위 확장')을 덧붙이지 않는다. 늘어남·줄어듦만 쓴다.
- 숫자는 '집계'에 있는 숫자만 쓴다. 새 숫자를 계산하거나 지어내지 않는다.
- 키워드는 작은따옴표로 묶는다 (예: '전자결재'). '검토'·'점검' 줄에는 집계의 키워드를 하나 이상 작은따옴표로 쓴다.
- '검토'·'점검' 줄은 '요구사항 예시'에 나온 실제 표현을 참고해 구체적인 요구사항 이름으로 쓴다. '(예: …)'를 쓸 때는 요구사항 예시의 이름을 그대로 옮긴다.
- '○○ 분야 위주'로 표시된 묶음은 그 분야 사업의 변화로 쓴다 (예: '행정·경영지원 분야 사업에서 '근태관리' 늘어남'). 업계 전체 흐름으로 쓰지 않는다.
- 집계에 없는 기술 동향, 원인, 전망을 덧붙이지 않는다.
- 한 줄에는 한 가지 내용만 쓴다. 문장을 이어 붙이지 않는다.

출력 예시 (형식만 참고. 키워드와 숫자는 반드시 집계에서 가져온다):
요약: 업계 동향 용어 중 '키워드A'·'키워드B' 비중이 늘어남
요약: 새로 나온 키워드 중 '키워드C'가 가장 많음
요약: '키워드D' 비중이 줄어듦
검토: '키워드C' 관련 요구사항(예: 키워드C 기반 조회 기능) 반영 검토 필요
점검: '키워드D' 요구사항이 아직 유효한지 확인 필요"""

REPORT_TAGS = {"요약": "summary", "검토": "add", "점검": "check"}
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
REPORT_EX_MAX = 40   # '(예: …)' 가 이보다 길면 요구사항 이름이 아니라 본문을 옮긴 것이라 괄호를 지움
REPORT_WATCH_MIN = 2  # 업계 동향 용어는 최근 구간 사업이 이만큼 이상일 때만 (0→1개 사업짜리는 방향을 말하기 어려움)
# 줄어든 키워드로 '늘어남'을 말하는 요약 줄 / 늘어난 키워드로 '줄어듦'을 말하는 줄을 가려내는 말
_UP_WORDS = re.compile(r"늘어|늘었|늘고|늘며|증가|새로|등장|확대|상승|올랐|오름|많아")
_DOWN_WORDS = re.compile(r"줄어|줄었|줄고|줄며|감소|사라|소멸|축소|하락|내렸|내림|적어")
_SAMPLE_TREND = re.compile(r"(?:사업|기관)\s*(?:수|규모|건수|개수)\S{0,2}\s*.{0,15}?(?:늘|줄|증가|감소|급증|급감|확대|축소)")


def _nums(text: str) -> set:
    return {n.replace(",", "") for n in _NUM.findall(text)}


def _share_up(r: dict) -> bool:
    """비중으로 본 방향 (사업 수는 구간마다 표본 크기가 달라 '13→14개 사업'인데 비중은 13%→3% 인 일이 있음)"""
    a, b = r.get("share_prev", 0), r.get("share_cur", 0)
    return b > a if a != b else r["cur"] > r["prev"]


BUNDLE_UP_N = 8     # 해설 입력에 넣는 늘어난 요구사항 묶음 수 (분류 상관없이 오름 폭 순)
BUNDLE_DOWN_N = 5   # 줄어든 묶음 수


def _bundle_rows(b: dict, key: str, n: int) -> list:
    """요구사항 묶음(report.bundles) → 해설용 행. 작은따옴표는 키워드 표시와 겹쳐 바꿈"""
    rows = [{**x, "label": g["label"]} for g in (b or {}).get("groups", []) for x in g[key]]
    rows.sort(key=lambda x: (-abs(x["diff"]), x["k"]))
    return [dict(r, k=r["k"].replace("'", "’")) for r in rows[:n]]


def _uses_bundles(b: dict | None) -> bool:
    return bool(b and any(g["rising"] or g["falling"] for g in b.get("groups", [])))


def _report_groups(kw: dict, n: int = 5, bundles: dict | None = None) -> dict:
    """{"up": [(이름, 행들, 종류)], "down": [...]} — 해설 입력을 늘어난 것·줄어든 것으로 나눔.
    요구사항 묶음이 있으면(2026-12-18 부터) 낱말 키워드 대신 묶음, 없으면(예전 리포트) 낱말 키워드. 업계 동향 용어는 둘 다"""
    watch = [r for r in kw.get("watch", []) if r["share_cur"] != r["share_prev"] or r["cur"] != r["prev"]]
    up_w = [r for r in watch if _share_up(r) and r["cur"] >= REPORT_WATCH_MIN][:n]
    down_w = [r for r in watch if not _share_up(r) and r["prev"] >= REPORT_WATCH_MIN][:n]
    if _uses_bundles(bundles):
        groups = {"up": [("늘어난 요구사항 묶음", _bundle_rows(bundles, "rising", BUNDLE_UP_N), "bundle"),
                         ("업계 동향 용어(비중 늘어남)", up_w, "kw")],
                  "down": [("줄어든 요구사항 묶음", _bundle_rows(bundles, "falling", BUNDLE_DOWN_N), "bundle"),
                           ("업계 동향 용어(비중 줄어듦)", down_w, "kw")]}
    else:
        groups = {"up": [("업계 동향 용어(비중 늘어남)", up_w, "kw"), ("신규 키워드", kw.get("new", [])[:n], "kw"),
                         ("증가 키워드", kw.get("up", [])[:n], "kw")],
                  "down": [("업계 동향 용어(비중 줄어듦)", down_w, "kw"), ("감소 키워드", kw.get("down", [])[:n], "kw"),
                           ("소멸 키워드", kw.get("gone", [])[:n], "kw")]}
    return {d: [x for x in g if x[1]] for d, g in groups.items()}


def report_dirs(kw: dict, n: int = 5, bundles: dict | None = None) -> dict:
    """{"up": {키워드}, "down": {키워드}, "sample": [{두 구간 표본 수}]} — 해설 입력에 넣은 키워드의 방향과 표본 크기
    (parse_report 가 줄을 가려낼 때 씀. 지난 문서 채우기로 표본이 102→437개처럼 흔들려 모델이 '사업 급증'으로 씀)"""
    out = {d: {r["k"] for _name, rows, _t in g for r in rows} for d, g in _report_groups(kw, n, bundles).items()}
    sample = [{str(kw["projects"]), str(kw["prev_projects"])}]
    if _uses_bundles(bundles):
        sample += [{str(bundles["orgs"]), str(bundles["prev_orgs"])}, {str(bundles["projects"]), str(bundles["prev_projects"])}]
    return {**out, "sample": sample}


def _fmt(r: dict, up: bool, kind: str) -> str:
    sign = "늘어남" if up else "줄어듦"
    if kind == "bundle":
        where = f", {r['sector']} 분야 위주" if r.get("sector") else ""
        return (f"'{r['k']}'({r['label']}{where}) 넣은 기관 비중 {r['share_prev']}%→{r['share_cur']}% "
                f"({sign}, 기관 {r['prev_orgs']}→{r['orgs']}곳)")
    return f"'{r['k']}' 비중 {r['share_prev']}%→{r['share_cur']}% ({sign}, 사업 {r['prev']}→{r['cur']}개)"


def report_facts(kw: dict, n: int = 5, bundles: dict | None = None) -> tuple[str, str]:
    """(집계 글, 요구사항 예시 글) — 모델에 줄 입력.
    늘어난 것·줄어든 것을 나눠 주고(섞어 주면 작은 모델이 줄어든 키워드를 '반영 검토'로 씀), 방향은 비중으로 표시.
    bundles(report.bundles)가 있으면 낱말 키워드 대신 요구사항 묶음(분류·기관 비중·실제 요구사항 문장).
    report.build 의 서술문(kw["summary"])은 늘어남·줄어듦이 한 문단에 섞이고 '~입니다' 체라 넣지 않음"""
    from . import report
    win = f"최근 {kw['months']}개월({kw['window'][0]}~{kw['window'][1]})", f"직전 {kw['months']}개월({kw['prev_window'][0]}~{kw['prev_window'][1]})"
    if _uses_bundles(bundles):
        lines = [f"비교: {win[0]} 기관 {bundles['orgs']}곳(사업 {bundles['projects']}개) vs "
                 f"{win[1]} 기관 {bundles['prev_orgs']}곳(사업 {bundles['prev_projects']}개). "
                 f"요구사항 묶음 = 비슷한 이름의 요구사항을 묶은 것, 괄호는 분류(기능·보안·품질 등)"]
    else:
        lines = [f"비교: {win[0]} 사업 {kw['projects']}개 vs {win[1]} 사업 {kw['prev_projects']}개"]
    ex_lines, seen = [], set()
    groups = _report_groups(kw, n, bundles)
    for d, title in (("up", "[늘어난 것 — '요약'·'검토'에 씀]"), ("down", "[줄어든 것 — '요약'·'점검'에만 씀. '검토'에 쓰지 않음]")):
        if not groups[d]:
            continue
        lines.append(title)
        for name, rows, kind in groups[d]:
            lines.append(f"{name}: " + ", ".join(_fmt(r, d == "up", kind) for r in rows))
            for r in rows[:(6 if kind == "bundle" else 3)]:
                for e in r.get("examples", [])[:1]:
                    t = (e.get("req") or "").strip()
                    if t and t not in seen:
                        seen.add(t)
                        body = report.clean_bullets(e.get("text") or "")[:80]   # 원문 글머리표('ㅇ')를 모델이 예시에 그대로 옮김
                        ex_lines.append(f"- [{r['k']}, {'늘어남' if d == 'up' else '줄어듦'}] {report.clean_bullets(t)}"
                                        + (f": {body}" if body else ""))
    if kw.get("small"):
        lines.append(f"주의: 구간별 사업이 {kw['small_sample']}개보다 적어 방향만 참고")
    return "\n".join(lines), "\n".join(ex_lines)


HANGUL_BASE = 0xAC00
_GAEJOSIK = [  # 모델이 '~습니다' 체로 쓴 경우 → 개조식 (앞에서부터 하나만 적용)
    (re.compile(r"(?:검토|반영|확인|포함|점검)(?:해야|하여야|할) (?:합니다|함|필요가 있습니다)$"), lambda m: m.group(0)[:2] + " 필요"),
    (re.compile(r"(?:시킬|할|될) 필요가 있습니다$"), lambda m: " 필요"),
    (re.compile(r"필요(?:가 있|합|함이 있)습니다$|필요합니다$"), lambda m: "필요"),
    (re.compile(r"있었습니다$"), lambda m: "있었음"),
    (re.compile(r"(있|없)습니다$"), lambda m: m.group(1) + "음"),
    (re.compile(r"(?:았|었|였)습니다$"), lambda m: m.group(0)[0] + "음"),
    (re.compile(r"했습니다$"), lambda m: "함"),
    (re.compile(r"됐습니다$"), lambda m: "됨"),
]


def _with_batchim(syl: str, jong: int) -> str:
    code = ord(syl) - HANGUL_BASE
    return chr(HANGUL_BASE + code - code % 28 + jong) if 0 <= code < 11172 else syl


def gaejosik(sentence: str) -> str:
    """'~했습니다'·'~합니다'·'~해야 합니다' → '~함'·'~함'·'~필요' (공문서 개조식 끝맺음)"""
    s = sentence.strip().rstrip(".").strip()
    for pat, rep in _GAEJOSIK:
        if pat.search(s):
            return _tidy(pat.sub(rep, s))
    m = re.search(r"(.)(습니다|니다)$", s)
    if m:
        syl = m.group(1)
        jong = (ord(syl) - HANGUL_BASE) % 28 if 0 <= ord(syl) - HANGUL_BASE < 11172 else -1
        if m.group(2) == "습니다" and jong not in (20, -1):
            syl += "음"  # 높습니다 → 높음, 많습니다 → 많음
        else:  # 했습니다 → 함, 늘어났습니다 → 늘어남 (ㅆ → ㅁ) / 합니다 → 함, 됩니다 → 됨 (ㅂ → ㅁ)
            syl = _with_batchim(syl, 16)
        return s[:m.start()] + syl
    return s


def _tidy(s: str) -> str:
    return re.sub(r"(을|를) (검토|확인|반영|포함|점검) 필요$", r" \2 필요", s).replace("  ", " ")


def _split(body: str) -> list[str]:
    """여러 문장을 이어 쓴 줄 → 문장들"""
    parts = re.split(r"(?<=다)\.\s+|(?<=[함됨음임])\.\s+", body)
    return [p.strip() for p in parts if p.strip()]


def _direction_problem(tag: str, keys: list[str], body: str, dirs: dict) -> str:
    """줄의 키워드 방향이 어긋나면 그 까닭, 맞으면 ''"""
    nums = _nums(body)
    if any(x <= nums for x in dirs.get("sample", [])) or _SAMPLE_TREND.search(body):
        return "분석한 사업 수(표본)를 동향으로 씀"
    up = [k for k in keys if k in dirs["up"]]
    down = [k for k in keys if k in dirs["down"]]
    if tag == "add":
        if not keys:
            return "검토 줄에 집계 키워드가 없음"
        if down and not up:
            return f"줄어든 키워드({', '.join(down)})를 반영 검토로 씀"
    elif tag == "check":
        if not keys:
            return "점검 줄에 집계 키워드가 없음"
        if up and not down:
            return f"늘어난 키워드({', '.join(up)})를 노후 점검으로 씀"
    elif keys:  # 방향 낱말이 한쪽뿐이면 그 줄의 키워드는 모두 그 방향이어야 함 ('A'·'B' 비중 감소 — A 가 늘어난 것이면 틀림)
        says_up, says_down = bool(_UP_WORDS.search(body)), bool(_DOWN_WORDS.search(body))
        if down and says_up and not says_down:
            return f"줄어든 키워드({', '.join(down)})를 늘어났다고 씀"
        if up and says_down and not says_up:
            return f"늘어난 키워드({', '.join(up)})를 줄어들었다고 씀"
    return ""


def parse_report(output: str, allowed: set, source: str | None = None,
                 dirs: dict | None = None) -> tuple[dict, list[dict]]:
    """모델 출력 → ({summary, add, check}, 버린 줄 [{text, why}]).
    - 집계에 없는 숫자가 들어간 줄은 버림
    - source(집계+예시 글)가 있으면: 작은따옴표로 묶은 키워드가 그 글에 없으면 버리고,
      '(예: …)' 가 실제 요구사항 예시에 없는 표현이면 괄호만 지움 (모델이 지어낸 예시)
    - dirs(report_dirs)가 있으면: 검토 줄은 늘어난 키워드, 점검 줄은 줄어든 키워드여야 하고,
      요약 줄이 줄어든 키워드를 '늘어남'으로(또는 반대로) 쓰면 버림"""
    out, dropped = {v: [] for v in REPORT_TAGS.values()}, []
    t = re.sub(r"<think>.*?</think>", "", output or "", flags=re.S)
    for line in t.splitlines():
        line = re.sub(r"^[\s\-*·•○◦❍■￮#]+", "", line).replace("**", "").strip()
        m = re.match(r"^(요약|검토|점검)\s*[:：]\s*(.+)$", line)
        if not m:
            continue
        tag = REPORT_TAGS[m.group(1)]
        for body in _split(m.group(2)):
            body = gaejosik(body)
            keys = re.findall(r"'([^']+)'", body)
            if source is not None:
                ex = re.search(r"\s*\(예\s*[:：]\s*([^)]*)\)", body)
                if ex and (ex.group(1).strip() not in source or len(ex.group(1).strip()) > REPORT_EX_MAX):
                    body = (body[:ex.start()] + body[ex.end():]).strip()
                bad = [k for k in keys if k not in source]
                if bad:
                    dropped.append({"text": body, "why": f"집계에 없는 키워드({', '.join(bad)})"})
                    continue
            # 실제 요구사항에서 그대로 옮긴 '(예: …)' 안의 숫자('200명 이상 동시 접속')는 지어낸 것이 아님
            ex = re.search(r"\s*\(예\s*[:：]\s*([^)]*)\)", body) if source is not None else None
            extra = _nums(body[:ex.start()] + body[ex.end():] if ex else body) - allowed
            if extra:
                dropped.append({"text": body, "why": f"집계에 없는 숫자({', '.join(sorted(extra))})"})
                continue
            why = _direction_problem(tag, keys, body, dirs) if dirs is not None else ""
            if why:
                dropped.append({"text": body, "why": why})
                continue
            out[tag].append(body)
    return out, dropped


def dropped_text(d) -> str:
    """버린 줄 한 개 → 'why: text' (예전 리포트는 문자열만 저장됨)"""
    return f"({d['why']}) {d['text']}" if isinstance(d, dict) else f"(집계에 없는 숫자) {d}"


def report_ai(data: dict, model: str | None = None, tries: int = 2) -> dict:
    """리포트 data(report.build) → AI 해설 {summary, add, check, dropped, model, at, seconds}"""
    from . import report
    data = report.without_ignored_watch(data)   # 리포트를 만든 뒤 '제외'한 업계 동향 용어는 해설에도 쓰지 않음
    kw, bundles = data["keywords"], data.get("bundles")
    if not kw.get("enough") and not _uses_bundles(bundles):
        return {}
    facts, exs = report_facts(kw, bundles=bundles)
    dirs = report_dirs(kw, bundles=bundles)
    allowed = _nums(facts) | {str(i) for i in range(1, 11)}  # 1~10 은 '2개 사업' 같은 서술에 흔해서 허용
    user = f"집계:\n{facts}" + (f"\n\n요구사항 예시 (실제 제안요청서):\n{exs}" if exs else "")
    model = model or settings.REPORT_MODEL
    t0 = time.time()
    best, best_dropped = None, []
    for _ in range(tries):
        raw = chat([{"role": "system", "content": REPORT_SYSTEM}, {"role": "user", "content": user}],
                   model, temperature=0.2, num_predict=700)
        parsed, dropped = parse_report(raw, allowed, facts + "\n" + exs, dirs)
        if best is None or sum(map(len, parsed.values())) > sum(map(len, best.values())):
            best, best_dropped = parsed, dropped
        if len(parsed["summary"]) >= 2 and (parsed["add"] or parsed["check"]) and not dropped:
            best, best_dropped = parsed, dropped
            break
    return {**best, "dropped": best_dropped, "model": model, "at": timezone.now().isoformat(timespec="seconds"),
            "seconds": round(time.time() - t0, 1)}
