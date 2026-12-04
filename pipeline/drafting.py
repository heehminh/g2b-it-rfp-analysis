"""
제안요청서 초안 작성 도우미 (규칙 기반, 외부 AI 없이 동작)

- 입력 양식(짧은 구절)을 제안요청서 문체("~하여야 함")로 바꾼 '제안 문장'을 만든다.
  사람이 고친 최종 세부내용은 따로 저장한다 (DraftItem.detail).
- 규칙에 맞지 않는 구절은 억지로 바꾸지 않고 그대로 둔다.
- 점검: 측정할 수 없는 표현, 다른 기관 이름
- 나중에 기관이 승인한 내부 AI가 생기면 suggest_detail 만 바꾸면 된다.
"""
import re

from django.conf import settings

# ---------------------------------------------------------------- 조사

HANGUL_START, HANGUL_END = 0xAC00, 0xD7A3
# 영문 약어를 읽을 때 받침이 생기는 글자 (L 엘, M 엠, N 엔, R 알)
BATCHIM_LETTERS = set("LMNRlmnr")
# 숫자를 읽을 때 받침이 생기는 숫자 (0 영, 1 일, 3 삼, 6 육, 7 칠, 8 팔, 10 십)
BATCHIM_DIGITS = set("013678")


def _last_sound_char(word: str) -> str:
    """괄호·공백·기호를 뺀 마지막 글자"""
    w = re.sub(r"\([^)]*\)\s*$", "", word.strip())  # 끝 괄호 설명 제외
    w = re.sub(r"[\s\W_]+$", "", w)
    return w[-1] if w else ""


def has_batchim(word: str) -> bool:
    ch = _last_sound_char(word)
    if not ch:
        return False
    code = ord(ch)
    if HANGUL_START <= code <= HANGUL_END:
        return (code - HANGUL_START) % 28 != 0
    if ch in BATCHIM_LETTERS:
        return True
    if ch.isdigit():
        return ch in BATCHIM_DIGITS
    return False


def josa(word: str, with_batchim: str, without: str) -> str:
    return word + (with_batchim if has_batchim(word) else without)


# ---------------------------------------------------------------- 문장 변환

SENTENCE_END = re.compile(r"(함|음|됨|임|있음|없음|다|요)\s*\.?$")
CLAUSE_HINT = re.compile(r"(하면|되면|하고|하여|해서|하는|되는|한다|된다|할 때|시에)(\s|$)")
VERBS = (
    "제공", "지원", "관리", "조회", "등록", "수정", "삭제", "연계", "구현", "구축", "처리", "출력",
    "생성", "저장", "검색", "발송", "승인", "반려", "지정", "설정", "변환", "통합", "자동화", "분석",
    "표시", "확인", "암호화", "백업", "복구", "이관", "점검", "기록", "통제", "인증", "배포", "전송", "연동",
)
VERB_TAIL = re.compile(r"^(?P<obj>.+?)\s+(?P<verb>" + "|".join(VERBS) + r")$")
POSSIBLE_TAIL = re.compile(r"^(?P<subj>.+?)\s*가능$")


def to_sentence(phrase: str) -> tuple[str, bool]:
    """짧은 구절 → 제안요청서 문장. (문장, 규칙 적용 여부)"""
    p = re.sub(r"\s+", " ", phrase or "").strip().lstrip("-·•○◦❍■ ").rstrip(".")
    if not p:
        return "", False
    if SENTENCE_END.search(p) or CLAUSE_HINT.search(p):
        return p, False  # 이미 문장이거나 절이 섞여 있으면 그대로
    # 끝에 붙은 괄호 설명은 대상 뒤로 옮김: "미리보기 가능 (20MB 이하)" → "미리보기(20MB 이하)가 가능하여야 함"
    paren = ""
    m = re.match(r"^(.*?)\s*(\([^()]*\))$", p)
    if m and m.group(1):
        p, paren = m.group(1), m.group(2)
    m = POSSIBLE_TAIL.match(p)
    if m:
        return f"{josa(m['subj'] + paren, '이', '가')} 가능하여야 함", True
    m = VERB_TAIL.match(p)
    if m:
        if m["verb"] in ("연계", "연동"):
            return f"{josa(m['obj'] + paren, '과', '와')} {m['verb']}하여야 함", True
        return f"{josa(m['obj'] + paren, '을', '를')} {m['verb']}하여야 함", True
    if p.endswith("기능"):
        return f"{josa(p + paren, '을', '를')} 제공하여야 함", True
    return f"{p}{paren} 기능을 제공하여야 함", True


def _lines(text: str) -> list[str]:
    return [x for x in (re.sub(r"\s+", " ", l).strip() for l in (text or "").splitlines()) if x]


def suggest_detail(item) -> tuple[str, list[str]]:
    """입력 양식 → 세부내용 제안 문장 (○ 글머리). (본문, 그대로 둔 구절 목록)"""
    out, untouched = [], []
    for line in _lines(item.actions) + _lines(item.constraints):
        sentence, ok = to_sentence(line)
        if sentence:
            out.append(sentence)
            if not ok:
                untouched.append(line)
    targets = [t.strip() for t in re.split(r"[,，、/]", item.integrations or "") if t.strip()]
    if targets:
        joined = ", ".join(targets)
        out.append(f"{josa(joined, '과', '와')} 연계하여야 함")
    return "\n".join(f"○ {s}" for s in out), untouched


def default_definition(item) -> str:
    return f"{item.name} 기능" if item.category == "SFR" else item.name


DEFAULT_OUTPUT = {
    "SFR": "요구사항 정의서, 화면 설계서, 프로그램 목록",
    "SIR": "인터페이스 정의서",
    "DAR": "데이터 이관 계획서, 데이터 이관 결과서",
    "TER": "테스트 계획서, 테스트 결과서",
    "SER": "보안 점검 결과서",
    "PER": "성능 시험 결과서",
    "ECR": "장비 구성도, 설치 확인서",
}


# ---------------------------------------------------------------- 점검

VAGUE_WORDS = ["최신", "최적", "최고", "우수한", "충분한", "적절한", "원활한", "신속한", "편리한", "다양한", "등 일체"]


def _org_names() -> list[str]:
    from .models import Project
    from .store import normalize_org

    ours = normalize_org(settings.OUR_ORG) if settings.OUR_ORG else ""
    names = set()
    for org, demand in Project.objects.values_list("org", "demand_org"):
        for n in (org, demand):
            n = normalize_org(n)
            if len(n) >= 3 and n != ours and not n.startswith("조달청"):
                names.add(n)
    return sorted(names, key=len, reverse=True)


def lint(item, org_names: list[str] | None = None) -> list[str]:
    text = " ".join([item.name, item.definition, item.detail or item.suggested_detail])
    flat = re.sub(r"\s", "", text)
    warnings = [f"측정하기 어려운 표현: '{w}'" for w in VAGUE_WORDS if w in text]
    for n in (org_names if org_names is not None else _org_names()):
        if n in flat:
            warnings.append(f"다른 기관 이름: '{n}'")
    return warnings
