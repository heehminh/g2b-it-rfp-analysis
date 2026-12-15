"""
제안요청서 초안 작성 도우미 (규칙 기반, 외부 AI 없이 동작)

1. 말로 쓴 문장 정리 (normalize): "결재 올리면 폰으로 알림 가게 해줘" → "결재 상신 시 모바일로 알림 발송"
2. 제안요청서 문장 (to_sentence): → "결재 상신 시 모바일로 알림을 발송하여야 함"
3. 문체 기준 적용 (styled): 참고 제안요청서의 끝맺음·글머리·자기 지칭·단어 선택 (style.Profile)
4. 비슷한 실제 문장 (style.similar): 참고 제안요청서에서 가장 비슷한 문장을 함께 보여 줌

- 규칙에 맞지 않는 구절은 억지로 바꾸지 않고 그대로 둔 뒤 알려 준다.
- 사람이 고친 최종 세부내용은 따로 저장한다 (DraftItem.detail).
- 나중에 기관이 승인한 내부 AI가 생기면 convert 만 바꾸면 된다.
"""
import re

from django.conf import settings

from . import style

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


def _drop_rieul(syllable: str) -> str:
    """'볼' → '보', '올릴' → '올리' (받침 ㄹ 제거). ㄹ 받침이 아니면 그대로"""
    code = ord(syllable) - HANGUL_START
    if 0 <= code <= HANGUL_END - HANGUL_START and code % 28 == 8:
        return chr(ord(syllable) - 8)
    return syllable


# ---------------------------------------------------------------- 1. 말로 쓴 문장 정리

# 말 단위 나누기: 줄바꿈, 문장부호, '그리고/또한', 동사 뒤 '~고 ', '~며 '
UNIT_SPLIT = re.compile(r"\n+|(?<=[.!?])\s+|\s+(?:그리고|또한|또)\s+|(?<=[하되돼주있없][고며]),?\s+")

# 문장 끝의 바람·요청 표현 (반복해서 떼어 냄)
TRAIL = re.compile(r"\s*(?:좋겠\S*|바람|바랍니다|원함|원해\S*|부탁\S*|합니다|해요|해|함|됨|필요\S*|고\s*싶\S*)$")

# 구어 표현 → 제안요청서 표현 (동사는 '~하' 형태로 남겨 뒤 규칙이 처리)
PHRASES = [
    (r"로그인\s?한\s?번(?:으로|에|만으로)", "통합인증(SSO)으로"),
    (r"한\s?번에", "일괄"),
    (r"(?:핸드폰|휴대폰|휴대전화|스마트폰|(?<![가-힣])폰)(?=으로|에서|에|을|이|도|\s|$)", "모바일"),
    (r"모바일으로", "모바일로"),
    (r"결재\s?(?:를\s?)?올리", "결재 상신하"),
    (r"결재\s?(?:를\s?)?올려", "결재 상신해"),
    (r"미리\s?볼", "미리보기할"),
    (r"미리\s?봐", "미리보기해"),
    (r"미리\s?보(?=[게고면며])", "미리보기하"),
    (r"알림(?:이)?\s?(?:가|오)(?=게|도록|야|고|면|$)", "알림 발송하"),
    (r"알림(?:이)?\s?(?:갔|왔)", "알림 발송했"),
    (r"알림(?:이)?\s?(?:가야|와야)", "알림 발송해야"),
    (r"에게\s?알림$", "에게 알림 발송"),
    (r"([할될볼쓸])\s?수\s?(?:있|잇)", r"\1 수 있"),   # 오타·붙여 쓰기: '작성할 수 잇게', '볼수있게'
    (r"(?<=수 )잇", "있"),
]
PHRASES = [(re.compile(a), b) for a, b in PHRASES]

# 고유어 동사 어간 → 한자어 (뒤에 '하'를 붙여 쓰는 말)
VERB_MAP = {
    "보내": "발송", "보여주": "표출", "보여": "표출", "띄우": "표출", "띄워": "표출", "바꾸": "변경", "바꿔": "변경",
    "고치": "수정", "고쳐": "수정", "지우": "삭제", "지워": "삭제", "없애": "삭제", "찾": "검색", "찾아": "검색",
    "올리": "등록", "올려": "등록", "내려받": "다운로드", "다운받": "다운로드", "뽑": "출력", "뽑아": "출력",
    "합치": "통합", "합쳐": "통합", "나누": "분리", "나눠": "분리", "알려주": "통보", "알려": "통보", "알리": "통보",
    "만들": "생성", "만들어": "생성", "넣": "입력", "넣어": "입력", "막": "차단", "막아": "차단",
    "모으": "취합", "모아": "취합", "남기": "기록", "남겨": "기록", "쌓": "축적", "쌓아": "축적",
    "보": "조회", "봐": "조회", "고르": "선택", "골라": "선택", "정하": "지정", "정해": "지정",
    "옮기": "이관", "옮겨": "이관", "가져오": "연계", "가져와": "연계", "불러오": "조회", "불러와": "조회",
    "받": "수신", "받아": "수신", "누르": "선택", "눌러": "선택", "확인하": "확인",
}
AUX = re.compile(r"(?:주세요|줘요|줘|주고|줬으면|주었으면|주면|주기)$")  # 보내줘 → 보내
# 문장 중간의 구어 동사: '메타데이터 만들고' → '메타데이터를 생성하고', '양식 줘서' → '양식을 제공하여'
MID_VERB = re.compile(r"(.+?)(고|어서|아서|서)")
MID_GIVE = {"줘서": "제공하여", "주어서": "제공하여", "주고": "제공하고", "줘": "제공하여"}
# 정리한 뒤에도 남은 구어 (이게 있으면 '규칙으로 바꾸지 못함'으로 표시)
LEFT_COLLOQUIAL = re.compile(r"(?:^|\s)\S*(?:줘서|해줘|줘|주고|해서|잇게|잇고|있게)(?=\s|$)")
ENDINGS = [  # 마지막 낱말의 어미 → 어간
    ("했으면", "하"), ("하였으면", "하"), ("됐으면", "되"), ("되었으면", "되"), ("있었으면", "있"), ("있으면", "있"),
    ("해야함", "하"), ("해야", "하"), ("하여야", "하"), ("돼야", "되"), ("되어야", "되"),
    ("하도록", "하"), ("되도록", "되"), ("하게", "하"), ("되게", "되"),
    ("하고", "하"), ("되고", "되"), ("하며", "하"), ("되며", "되"), ("하기", "하"), ("되기", "되"),
    ("있도록", "있"), ("있어야", "있"), ("있게", "있"), ("있음", "있"), ("있어", "있"), ("있고", "있"),
    ("해", "하"), ("돼", "되"), ("함", "하"), ("됨", "되"),
]
UI_NOUNS = ("화면", "메뉴", "페이지", "대시보드", "보고서", "팝업", "버튼", "양식", "목록", "게시판")
NEGATION = re.compile(r"(?:^|\s)(?:못|안)\s|지\s?(?:않|못|말)|(?:않|없|말)(?:게|도록)")
FORMAL_END = re.compile(r"((하여야|되어야|해야|어야|여야)\s?(함|한다)|[할될]\s?것|있음|없음|됨|임|함)\.?$")
VAGUE_COLLOQUIAL = ("빨리", "빠르게", "쉽게", "편하게", "편리하게", "알아서", "깔끔하게", "예쁘게")


def split_units(text: str) -> list[str]:
    units = []
    for u in UNIT_SPLIT.split(text or ""):
        u = re.sub(r"\s+", " ", u or "").strip().lstrip("-·•○◦❍■￮ >→=*※").rstrip(".!?, ")  # '->', '=>', '→' 등도 뗌
        if u:
            units.append(u)
    return units


# 하위 항목 표시: 줄 앞 '-', '->', 'ㄴ', '└', 두 칸 이상 들여쓰기
SUB_MARK = re.compile(r"^(?:\s{2,}|\t|->|=>|[-–—ㄴ└→])")


def split_units_with_level(text: str) -> list[tuple[str, int]]:
    """[(말 한 단위, 단계)] — 단계 0 = 항목, 1 = 바로 위 항목의 하위 항목.
    '회의록 문서작성 기능 / - 메타데이터 만들고 / - 양식 줘서 …' → 첫 줄 0, 나머지 1.
    위에 항목 줄이 없으면('- a / - b' 만 있음) 모두 0"""
    out, has_top = [], False
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        sub = bool(SUB_MARK.match(line)) and has_top
        if not SUB_MARK.match(line):
            has_top = True
        out += [(u, 1 if sub else 0) for u in split_units(line)]
    return out


def _noun_verb(stem: str) -> str | None:
    """어간 → 명사형 동사 ('조회하' → '조회', '보내' → '발송'). 모르면 None"""
    if stem in VERB_MAP:
        return VERB_MAP[stem]
    if len(stem) >= 2 and stem[-1] in "하되" and re.fullmatch(r"[가-힣A-Za-z0-9()]+", stem[:-1]):
        return stem[:-1]
    return None


def normalize(unit: str) -> tuple[str, str, bool]:
    """말 한 단위 → (구절, 방식, 정리 여부). 방식: 'can'(~할 수 있어야) / 'must' / 'provide' / 'phrase'(이미 구절)"""
    if FORMAL_END.search(unit):
        return unit, "phrase", False
    if NEGATION.search(unit):  # '못 보게', '안 되게' 같은 부정은 규칙으로 바꾸지 않음
        return unit, "skip", False
    t = unit
    for pat, rep in PHRASES:
        t = pat.sub(rep, t)
    prev = None
    while prev != t:  # 끝의 '좋겠어', '필요해', '해 주세요' 등을 반복해서 뗌
        prev = t
        t = TRAIL.sub("", t).strip()
    if not t:
        return unit, "phrase", False
    words = t.split(" ")

    # 문장 중간의 조건: '등록하면' → '등록 시', '올리면' → '등록 시'
    for i, w in enumerate(words[:-1]):
        m = re.fullmatch(r"(.+?)(하면|되면|으면|면)", w)
        if m and m.group(1) not in ("", "어떻"):
            nv = m.group(1) if m.group(2) in ("하면", "되면") else _noun_verb(m.group(1))
            if nv:
                words[i] = f"{nv} 시"
    # 문장 중간의 구어 동사: '만들고' → '생성하고', '줘서' → '제공하여' (앞 낱말에 조사가 없으면 '을/를')
    for i, w in enumerate(words[:-1]):
        new = MID_GIVE.get(w)
        if not new:
            m = MID_VERB.fullmatch(w)
            if m and m.group(1) in VERB_MAP:
                new = VERB_MAP[m.group(1)] + ("하고" if m.group(2) == "고" else "하여")
        if new:
            words[i] = new
            if i and re.fullmatch(r"[가-힣A-Za-z0-9]+", words[i - 1]) and not PARTICLE_END.search(words[i - 1]) \
                    and not words[i - 1].endswith(("하고", "하여", "시")):
                words[i - 1] = josa(words[i - 1], "을", "를")
    # 꾸밈말: '보여주는 화면' → '표출하는 화면'
    for i, w in enumerate(words[:-1]):
        m = re.fullmatch(r"(.+?)(는|ㄴ)", w)
        if m and m.group(1) in VERB_MAP:
            words[i] = VERB_MAP[m.group(1)] + "하는"
            if i and not re.search(r"(을|를|이|가|은|는|의|에|로|와|과)$", words[i - 1]):
                words[i - 1] = josa(words[i - 1], "을", "를")

    # 끝 낱말이 구어 동사+'고'('메타데이터 만들고' 처럼 줄을 나눠 쓴 경우) → '생성하고'
    m = MID_VERB.fullmatch(words[-1])
    if m and m.group(1) in VERB_MAP and m.group(2) == "고" and len(words) >= 2:
        words[-1] = VERB_MAP[m.group(1)] + "하고"
        if re.fullmatch(r"[가-힣A-Za-z0-9]+", words[-2]) and not PARTICLE_END.search(words[-2]):
            words[-2] = josa(words[-2], "을", "를")
    last = AUX.sub("", words[-1]) or words[-1]
    if last != words[-1] and last.endswith(("해", "돼")):  # 해줘 → 하, 연동돼줘 → 연동되
        last = last[:-1] + ("하" if last.endswith("해") else "되")
    # '연동돼야 하(고)' 처럼 '~야' 뒤의 '하'는 뗌
    if last in ("하", "해", "되", "돼", "하고", "되고", "하며") and len(words) >= 2 and words[-2].endswith("야"):
        words = words[:-1]
        last = words[-1]
    # '가게 해줘' 처럼 '하'만 남으면 앞 낱말의 '~게/~도록'을 뗌
    if last == "하" and len(words) >= 2 and re.search(r"(게|도록)$", words[-2]):
        words = words[:-1]
        last = re.sub(r"(게|도록)$", "", words[-1])
    for end, stem in ENDINGS:
        if last.endswith(end) and len(last) > len(end) - (1 if stem in ("하", "되", "있") else 0):
            last = last[: len(last) - len(end)] + stem
            break
    else:
        last = re.sub(r"(게|도록)$", "", last)
        if last.endswith("야") and _noun_verb(last[:-1]):  # 가져와야 → 가져와
            last = last[:-1]
    words[-1] = last

    # '~할 수 있' → 할 수 있어야 (can)
    if len(words) >= 3 and words[-1] == "있" and words[-2] == "수":
        verb = words[-3]
        stem = verb[:-1] if verb.endswith("을") else verb[:-1] + _drop_rieul(verb[-1])
        nv = _noun_verb(stem)
        if not nv:
            return unit, "phrase", False
        core = " ".join(words[:-3] + [nv])
        return _clean_core(core), "can", True

    nv = _noun_verb(words[-1])
    if nv:
        words[-1] = nv
        return _clean_core(" ".join(words)), "must", True
    if words[-1] in UI_NOUNS or words[-1].endswith(UI_NOUNS):
        return _clean_core(" ".join(words)), "provide", True
    # 끝이 명사형 동사(연동이, 조회가 등) → 조사 떼고 구절로
    m = re.fullmatch(r"(.+?)(이|가)", words[-1])
    if m and m.group(1).endswith(style_verbs()):
        words[-1] = m.group(1)
        return _clean_core(" ".join(words)), "must", True
    t = " ".join(words)
    return t, "phrase", t != unit


def _clean_core(core: str) -> str:
    """'랑/이랑' → '와/과', 보조사 '도' 떼기, 명사 뒤 '나/이나' → '및' ('일시나 참석자' → '일시 및 참석자')"""
    core = re.sub(r"(?<!\S)([가-힣]{2,}?)(이나|나)(?= \S)",
                  lambda m: m.group(0) if m.group(0) in NA_KEEP or m.group(1).endswith(("거", "하", "되"))
                  else m.group(1) + " 및", core)
    core = re.sub(r"(\S+?)(?:이랑|랑)(?=\s)", lambda m: josa(m.group(1), "과", "와"), core)
    core = re.sub(r"(\S{2,}?)도(?=\s)", lambda m: m.group(1) if m.group(0) not in KEEP_DO else m.group(0), core)
    return re.sub(r"\s+", " ", core).strip()


KEEP_DO = {"온도", "속도", "제도", "용도", "한도", "정도", "강도", "빈도", "난이도", "만족도", "혼잡도", "정확도",
           "신뢰도", "중요도", "진척도", "기여도", "인지도", "밀도", "각도", "습도", "고도", "지도", "시도", "선도", "적합도"}


# ---------------------------------------------------------------- 2. 제안요청서 문장

SENTENCE_END = re.compile(r"(함|음|됨|임|있음|없음|다|요|것)\s*\.?$")
CLAUSE_HINT = re.compile(r"(하면|되면|하고|하여|해서|하는|되는|한다|된다|할 때|시에)(\s|$)")
VERBS = (
    "제공", "지원", "관리", "조회", "등록", "수정", "삭제", "연계", "구현", "구축", "처리", "출력",
    "생성", "저장", "검색", "발송", "승인", "반려", "지정", "설정", "변환", "통합", "자동화", "분석",
    "표시", "확인", "암호화", "백업", "복구", "이관", "점검", "기록", "통제", "인증", "배포", "전송", "연동",
    "표출", "변경", "통보", "차단", "취합", "축적", "선택", "수신", "입력", "다운로드", "분리", "상신", "적용",
    "보관", "공유", "제한", "갱신", "동기화", "예약", "작성", "첨부", "업로드", "인쇄", "정렬", "집계", "산출",
    "계산", "검증", "모니터링", "발급", "신청", "회수", "열람", "배정", "추출", "개선",
)
VERB_TAIL = re.compile(r"^(?P<obj>.+?)\s+(?P<verb>" + "|".join(VERBS) + r")$")
POSSIBLE_TAIL = re.compile(r"^(?P<subj>.+?)\s*가능$")
# 이미 조사가 붙어 있으면 새로 붙이지 않음 ('로' 로 끝나는 명사는 예외)
CLAUSE_END = re.compile(r"(게|도록|며|면서|[하되있없]고|[하되]여서|해서)$")  # '못 하게', '조회하고' 등
VERBAL_END = re.compile(r"(게|도록|며|요|줘|해)$")
PARTICLE_END = re.compile(r"(을|를|이|가|은|는|와|과|에|에서|에게|으로|로|의|부터|까지)$")
RO_NOUNS = {"경로", "도로", "통로", "회로", "선로", "진로", "항로", "철로", "수로", "대로", "기로"}


def style_verbs() -> tuple:
    return VERBS


def _has_particle(obj: str) -> bool:
    last = obj.split(" ")[-1]
    if last in RO_NOUNS:
        return False
    return bool(PARTICLE_END.search(last)) and len(last) >= 2


ADVERBS = ("자동으로", "일괄", "즉시", "실시간으로", "자동", "주기적으로", "일괄로", "정기적으로")
NA_KEEP = {"하나", "그러나", "누구나", "언제나", "어디나", "무엇이나", "얼마나", "혹은"}


def _with(obj: str, verb: str) -> str:
    """대상 + 동사에 맞는 조사. '정보 자동으로 저장' 처럼 꾸밈말이 끝에 있으면 그 앞 낱말에 붙임"""
    words = obj.split(" ")
    if len(words) >= 2 and words[-1] in ADVERBS and verb not in ("연계", "연동", "통합"):
        head = " ".join(words[:-1])
        if not _has_particle(head):
            return f"{josa(head, '을', '를')} {words[-1]}"
        return obj
    if verb in ("연계", "연동", "통합"):
        if _has_particle(obj) and not re.search(r"(와|과)$", obj):
            return obj  # 'ERP에서 연계' 처럼 다른 조사가 있으면 그대로
        base = re.sub(r"(와|과|하고)$", "", obj)
        return josa(base, "과", "와") if verb != "통합" or base != obj else josa(base, "을", "를")
    if _has_particle(obj):
        return obj
    return josa(obj, "을", "를")


def to_sentence(phrase: str, mode: str = "phrase") -> tuple[str, bool]:
    """구절 → 제안요청서 문장 ('~하여야 함' 기준형). (문장, 규칙 적용 여부)"""
    p = re.sub(r"\s+", " ", phrase or "").strip().lstrip("-·•○◦❍■￮ ").rstrip(".")
    if not p:
        return "", False
    if mode == "skip" or (mode == "phrase" and (SENTENCE_END.search(p) or CLAUSE_HINT.search(p)
                                                 or VERBAL_END.search(p))):
        return p, False  # 이미 문장이거나 절·말끝이 남아 있으면 그대로
    # 끝에 붙은 괄호 설명은 대상 뒤로 옮김: "미리보기 가능 (20MB 이하)" → "미리보기(20MB 이하)가 가능하여야 함"
    paren = ""
    m = re.match(r"^(.*?)\s*(\([^()]*\))$", p)
    if m and m.group(1):
        p, paren = m.group(1), m.group(2)
    if mode == "provide":
        return f"{josa(p + paren, '을', '를')} 제공하여야 함", True
    m = VERB_TAIL.match(p)
    if mode == "can":
        if m and m["verb"] not in ("제공",):
            return f"{_with(m['obj'] + paren, m['verb'])} {m['verb']}할 수 있어야 함", True
        return f"{josa(p + paren, '이', '가')} 가능하여야 함", True
    if CLAUSE_END.search((m["obj"] if m else p).split(" ")[-1]):
        return phrase.strip(), False  # 앞부분이 절이면 억지로 바꾸지 않음
    m2 = POSSIBLE_TAIL.match(p)
    if m2:
        return f"{josa(m2['subj'] + paren, '이', '가')} 가능하여야 함", True
    if m:
        return f"{_with(m['obj'] + paren, m['verb'])} {m['verb']}하여야 함", True
    if p.endswith("기능"):
        return f"{josa(p + paren, '을', '를')} 제공하여야 함", True
    return f"{p}{paren} 기능을 제공하여야 함", True


# ---------------------------------------------------------------- 3. 문체 기준 적용

_PASSIVE = re.compile(r"^(?P<head>.*\S)(?P<j>이|가) (?P<rest>.*?)(?P<v>[가-힣]+?)되어야 함$")


def _passive_noun(s: str) -> str:
    """'N이/가 … V되어야 함' → 'N … V' ('기능이 제공되어야 함' → '기능 제공').
    조사가 앞 글자 받침과 맞을 때만 (평가 결과 저장되어야 함 의 '가'는 조사가 아님)"""
    m = _PASSIVE.match(s)
    if not m or has_batchim(m["head"]) != (m["j"] == "이"):
        return re.sub(r"되어야 함$", "", s).strip()
    return f"{m['head']} {m['rest']}{m['v']}".strip()


def styled(sentence: str, profile: "style.Profile") -> str:
    """기준형('~하여야 함') 문장 → 참고 문서의 끝맺음·단어·자기 지칭"""
    s = sentence
    for a, b in profile.prefer.items():
        s = re.sub(a + r"(?=하여야|할 수|하는|되는|와|과|을|를|\s|$)", b, s)
        s = re.sub(r"(\S+)(와|과) " + b, lambda m: f"{josa(m.group(1), '과', '와')} {b}", s)
    if profile.self_term != "발주기관":
        s = s.replace("발주기관", profile.self_term)
    e = profile.ending
    if e == "해야 함":
        s = re.sub(r"하여야 함$", "해야 함", s)
    elif e == "할 것":
        s = re.sub(r"할 수 있어야 함$", "할 수 있을 것", s)
        s = re.sub(r"하여야 함$", "할 것", s)
    elif e == "하여야 한다":
        s = re.sub(r"하여야 함$", "하여야 한다", s)
        s = re.sub(r"있어야 함$", "있어야 한다", s)
    elif e == "명사형":
        s = _passive_noun(s)
        s = re.sub(r"^(.*?)\s?(을|를|이|가|와|과) (\S+?)하여야 함$", r"\1 \3", s)
        s = re.sub(r"^(.*?)(을|를) (\S+?)할 수 있어야 함$", r"\1 \3 가능", s)
        s = re.sub(r"^(.*?)(\S+?)할 수 있어야 함$", r"\1\2 가능", s)
        s = re.sub(r"하여야 함$", "", s).strip()
        s = re.sub(r"(\S+) 기능 제공$", r"\1 기능 제공", s)
    return s


# ---------------------------------------------------------------- 4. 묶어서 변환

def convert(text: str, profile: "style.Profile | None" = None, with_similar: bool = False) -> list[dict]:
    """여러 줄의 말·구절 → [{원문, 문장, 정리됨, 규칙적용, 비슷한 문장}]"""
    profile = profile or style.DEFAULT
    out = []
    for unit, level in split_units_with_level(text):
        phrase, mode, normalized = normalize(unit)
        sentence, ok = to_sentence(phrase, mode)
        if ok and LEFT_COLLOQUIAL.search(sentence):
            ok = False  # 구어가 남은 채로 '변환됨'이라 하지 않음 (예: '양식 줘서 … 잇 기능 제공')
        if ok:
            sentence = styled(sentence, profile)
        else:
            sentence = unit  # 바꾸지 못한 말은 원래 쓴 그대로
        row = {"original": unit, "phrase": phrase, "sentence": sentence, "ok": ok, "normalized": normalized,
               "level": level}
        if with_similar:
            row["similar"] = style.similar(profile, phrase if ok else unit)
        out.append(row)
    return out


def bullet_line(sentence: str, profile: "style.Profile", level: int = 0) -> str:
    return f"  {profile.sub_bullet} {sentence}" if level else f"{profile.bullet} {sentence}"


def bulletize(sentences: list, profile: "style.Profile") -> str:
    """문장 목록 → 글머리 붙인 세부내용. 항목은 문장 또는 (문장, 단계)"""
    rows = [s if isinstance(s, tuple) else (s, 0) for s in sentences]
    return "\n".join(bullet_line(s, profile, lv) for s, lv in rows if s)


def suggest_detail(item, profile: "style.Profile | None" = None) -> tuple[str, list[str]]:
    """입력 양식 → 세부내용 제안 문장 (참고 문서 글머리). (본문, 그대로 둔 구절 목록)"""
    profile = profile or style.DEFAULT
    # '하고 싶은 것'과 '제약 조건'은 따로 나눔 (제약의 '- …' 줄이 마지막 기능의 하위 항목이 되지 않게)
    rows = convert(item.actions or "", profile) + convert(item.constraints or "", profile)
    out = [(r["sentence"], r["level"]) for r in rows if r["sentence"]]
    untouched = [r["original"] for r in rows if not r["ok"]]
    targets = [t.strip() for t in re.split(r"[,，、/]", item.integrations or "") if t.strip()]
    if targets:
        out.append(styled(f"{josa(', '.join(targets), '과', '와')} 연계하여야 함", profile))
    return bulletize(out, profile), untouched


def default_definition(item, profile: "style.Profile | None" = None) -> str:
    profile = profile or style.DEFAULT
    tail = profile.def_tails.get(item.category)
    if tail:
        return f"{item.name} {tail}"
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

VAGUE_WORDS = ["최신", "최적", "최고", "우수한", "충분한", "적절한", "원활한", "신속한", "편리한", "다양한", "등 일체",
               *VAGUE_COLLOQUIAL]


def _org_names() -> list[str]:
    from .models import Project
    from .store import normalize_org

    ours = normalize_org(settings.OUR_ORG) if settings.OUR_ORG else ""
    names = set()
    # 제안요청서 문장을 가져올 수 있는 기관(요구사항이 있는 사업)만: 목록만 모은 수만 개 기관은 제외
    for org, demand in Project.objects.filter(requirements__isnull=False).distinct().values_list("org", "demand_org"):
        for n in (org, demand):
            n = normalize_org(n)
            if len(n) >= 3 and n != ours and not n.startswith("조달청"):
                names.add(n)
    return sorted(names, key=len, reverse=True)


# 세부내용에 남은 말투 (규칙으로 못 바꾼 줄)
COLLOQUIAL_END = re.compile(r"(줘|줘요|주세요|해요|어요|아요|해|게|도록|좋겠\S*|싶\S*|잖아|거든)$")


def colloquial_lines(detail: str) -> list[str]:
    out = []
    for line in (detail or "").splitlines():
        t = re.sub(r"^[\s\-·•○◦❍■□￮◯]+", "", line).rstrip(" .")
        if t and (COLLOQUIAL_END.search(t) or NEGATION.search(t)) and not FORMAL_END.search(t):
            out.append(t)
    return out


def lint(item, org_names: list[str] | None = None, biz_type: str = "", params: dict | None = None) -> list[str]:
    final = item.detail or item.suggested_detail
    text = " ".join([item.name, item.definition, final])
    flat = re.sub(r"\s", "", text)
    warnings = [f"말투 정리 안 된 문장: '{t}'" for t in colloquial_lines(final)]
    warnings += [f"측정하기 어려운 표현: '{w}'" for w in VAGUE_WORDS if w in text]
    lines = [re.sub(r"\s", "", x) for x in text.splitlines()]
    for n in (org_names if org_names is not None else _org_names()):
        if n in flat and any(not _cited(x, m.start(), m.end()) for x in lines for m in re.finditer(re.escape(n), x)):
            warnings.append(f"다른 기관 이름: '{n}'")
    return warnings + leftover_warnings(item, biz_type) + param_warnings(item, params)


def param_warnings(item, params: dict | None) -> list[str]:
    """성능·보안 고르기 칸에서 정한 값(Draft.meta["params"])과 다른 수치가 세부내용에 있으면 알림
    (다른 기관 제안요청서에서 가져온 '3초 이내'가 고른 '2초 이내'와 함께 들어간 경우)"""
    from . import reqparams
    out = []
    text = item.detail or item.suggested_detail or ""
    for key, chosen in (params or {}).items():
        p = reqparams.BY_KEY.get(key)
        if not p or p.pattern is None or not p.warn or item.category != p.category:
            continue
        want = reqparams.values_in(chosen if key != "resp" else f"응답 {chosen}", p) or {chosen}
        other = sorted(reqparams.values_in(text, p) - want)
        if other:
            out.append(f"{p.label}을(를) '{chosen}'(으)로 정했는데 다른 값이 있음: {', '.join(other)}")
    return out


# 기관 이름 바로 앞뒤(같은 줄)에 지침·가이드를 가리키는 말이 있으면 다른 사업의 흔적이 아니라 인용.
# 뒤: '행정안전부 「소프트웨어 개발보안 가이드」', '행정안전부에서 발간한', '정보통신산업진흥원(NIPA) SW사업정보저장소'
# 앞: 준수 표준 표의 '… 웹 접근성 지침 │ 한국지능정보사회진흥원'. 2026-12-14 오탐: 시큐어코딩 요구사항의 행정안전부
_CITE = re.compile(r"「|『|」|』|가이드|지침|고시|훈령|예규|기준|규정|표준|발간|배포|제정|매뉴얼|안내서|인증|저장소|나라장터|홈택스")
CITE_WINDOW = 15   # 띄어쓰기를 뺀 글자 수


def _cited(line: str, start: int, end: int) -> bool:
    return bool(_CITE.search(line[end:end + CITE_WINDOW]) or _CITE.search(line[max(0, start - CITE_WINDOW):start]))


# ---------------------------------------------------------------- 초안 점검 (다른 제안요청서에서 가져온 글의 찌꺼기)
# 사람이 고칠 곳을 알려 주기만 함 (글은 바꾸지 않음). 규칙은 2026-12-14 예시 초안(차세대 통합 ERP)의 검토 의견에서.

_BULLET_HEAD = re.compile(r"^\s*(?:[◦○￮❍•·■□◯●▪-]|ㅇ(?=\s))\s*")
_SLOT = re.compile(r"\[(?:수치|작성 필요|발주기관 확정 필요|OO|○○)[^\]]*\]")
_NESTED_BULLET = re.compile(r"^\s*(?:[◦○￮❍•·■□◯●]|ㅇ(?=\s))\s*-\s")
# 다음 장·절 제목이 줄 끝에 붙음: '... 이행하여야 함 바. 운영 및 유지보수 요구사항', 줄 전체가 '프로젝트 지원 요구사항'
_TAIL_HEAD = re.compile(r"(?:^|\s)(?:[가-하]\.|\d+\.|[IVX]+\.)\s*[가-힣·/ ]{2,30}(?:요구사항|요건)\s*$")
_LONE_HEAD = re.compile(r"^[가-힣·/ ]{2,25}(?:요구사항|요건)$")
_SEE_BELOW = re.compile(r"(?:아래와|다음과)\s*같(?:은|이)")
# 다른 사업 규모 흔적: '사용자 라이선스 ... 70명', '타 클라우드'
_HEADCOUNT = re.compile(r"(?:라이선스|사용자|user|유저)[^\n]{0,40}?(\d[\d,]*)\s*(?:명|copy|카피|user|유저|개)", re.I)
_FOREIGN_SETUP = ["타 클라우드", "타클라우드", "임차 서버", "기존 장비 재활용"]
# 장비 구매 사업에서 온 표현 (SW 개발 사업에는 맞지 않음)
_PURCHASE = re.compile(r"신품\s*(?:으로\s*)?교체|시스템\s*구입|구입\s*(?:완료|시스템|한\s*시스템)|납품\s*장비")
SW_BIZ = {"신규 구축", "고도화", "유지보수·운영", "ISP·컨설팅"}
# 기능(SFR)에 들어오면 안 되는 일: 이름 → 맞는 분류
_NOT_FUNCTION = [(re.compile(r"교육\s*(?:계획|훈련|실시|결과)|매뉴얼|하자\s*보수|기술\s*지원"), "프로젝트 지원(PSR)"),
                 (re.compile(r"보안\s*(?:관리\s*)?(?:지침|서약|교육)"), "보안(SER)"),
                 (re.compile(r"산출물|사업수행계획|투입\s*인력|인력\s*교체"), "프로젝트 관리(PMR)")]
_OUTPUT_TOPICS = ["교육", "매뉴얼"]
_NAME_SUFFIX = re.compile(r"(?:관리|기능|처리|업무|지원|시스템|요구사항|요건)+$")
_NAME_GENERIC = {"기능", "관리", "시스템", "공통", "일반", "기본", "업무", "정보", "처리", "지원", "서비스", "요구사항"}
# 같은 것을 다르게 부르는 이름 (중복 찾기용)
_SYNONYMS = [("4대보험", "사회보험"), ("휴가", "연차"), ("퇴직금", "퇴직"), ("결재", "전자결재")]


def _lines(text: str) -> list[str]:
    return [x for x in (text or "").splitlines() if x.strip()]


def _bare(line: str) -> str:
    return _BULLET_HEAD.sub("", line).strip()


def _core(name: str) -> str:
    """중복 비교용 이름: 띄어쓰기·끝의 '관리/기능'을 떼고 같은 뜻 이름을 하나로"""
    s = re.sub(r"[\s·,/()]", "", name or "")
    for a, b in _SYNONYMS:
        s = s.replace(a, b)
    return _NAME_SUFFIX.sub("", s) or s


def leftover_warnings(item, biz_type: str = "") -> list[str]:
    final = item.detail or item.suggested_detail
    category = getattr(item, "category", "")
    lines = _lines(final)
    out = []
    slots = _SLOT.findall(final)
    if slots:
        out.append(f"채우지 않은 자리표시 {len(slots)}곳: '{slots[0]}'")
    bare = [_bare(x) for x in lines]
    for i, b in enumerate(bare):
        # 괄호가 안 닫힌 채 끝난 줄이 다른 줄의 앞부분이면 잘린 채 되풀이된 것
        if b.count("(") > b.count(")") and any(o != b and o.startswith(b) for o in bare):
            out.append(f"잘린 채 한 번 더 나온 줄: '{b[:30]}'")
        elif b.count("(") > b.count(")") and i == len(bare) - 1:
            out.append(f"끝이 잘린 줄: '{b[:30]}'")
    for i, x in enumerate(lines):
        if _NESTED_BULLET.match(x):
            out.append(f"글머리가 겹친 줄: '{x.strip()[:30]}'")
        b = _bare(x)
        # 줄 전체가 '○○ 요구사항'이면 아래 하위 줄이 없을 때만 (하위 줄이 있으면 그 묶음의 제목)
        has_child = i + 1 < len(lines) and lines[i + 1].startswith((" ", "\t"))
        m = _TAIL_HEAD.search(b)
        if m or (_LONE_HEAD.match(b) and not has_child):
            out.append(f"다른 장 제목이 섞임: '{(m.group(0) if m else b).strip()}'")
    for i, x in enumerate(lines):
        if _SEE_BELOW.search(x) and len(lines) - i - 1 < 2:
            out.append("'아래와 같은' 뒤에 목록이 없음")
    if len(lines) <= 1 and category == "SFR":
        out.append("세부내용이 한 줄뿐 — 기능을 더 적어야 함")
    m = _HEADCOUNT.search(final)
    if m:
        out.append(f"사용자·라이선스 수 '{m.group(0).split()[-1]}' — 다른 사업의 규모일 수 있음")
    out += [f"다른 사업의 구축 방식: '{w}'" for w in _FOREIGN_SETUP if w in final]
    if biz_type in SW_BIZ:
        m = _PURCHASE.search(final)
        if m:
            out.append(f"장비 구매 사업 표현: '{m.group(0)}'")
    if category == "SFR":
        for pat, where in _NOT_FUNCTION:
            if pat.search(item.name):
                out.append(f"기능 요구사항이 아님 — {where}으로 옮길 것")
                break
    # 명칭의 낱말이 정의에 하나도 없으면 다른 요구사항의 정의가 붙은 것 ('회계관리 프로세스' ↔ 자산 정의)
    words = [w for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", item.name or "") if w not in _NAME_GENERIC]
    words = [_NAME_SUFFIX.sub("", w) or w for w in words]
    defin = re.sub(r"\s", "", item.definition or "")
    grams = {w[i:i + 2] for w in words for i in range(len(w) - 1)}
    if grams and defin and re.sub(r"\s", "", item.name) not in defin and not any(g in defin for g in grams):
        out.append(f"명칭과 정의가 맞지 않음: 정의 '{item.definition[:30]}'")
    # 산출정보가 내용과 맞지 않음 ('하자보수'·'기술지원'에 교육계획서·매뉴얼). 분류마다 같은 산출정보를 붙여 생김.
    # 품질·성능처럼 산출정보 이름이 내용 낱말과 달라도 맞는 경우가 많아, 교육·매뉴얼만 봄
    topics = [t for t in _OUTPUT_TOPICS if t in re.sub(r"\([^)]*\)", "", getattr(item, "output", "") or "")]
    body = " ".join([item.name, item.definition, final])
    if topics and not any(t in body for t in _OUTPUT_TOPICS):
        out.append(f"산출정보가 내용과 맞지 않음: '{item.output[:30]}'")
    return list(dict.fromkeys(out))


def duplicate_warnings(items) -> list[str]:
    """같은 분류 안에서 겹치는 요구사항. items 에 display_id 가 있으면 그것으로 표시"""
    def label(it):
        return getattr(it, "display_id", "") or f"{it.category}-{it.seq:03d}"
    from . import gaps
    out, seen = [], set()
    for a in items:
        ca = _core(a.name)
        heads = {_core(_bare(x)): _bare(x) for x in _lines(a.detail or a.suggested_detail)
                 if not x.startswith((" ", "\t")) and len(_bare(x)) <= 15}
        for b in items:
            if b is a or b.category != a.category or (b.pk, a.pk) in seen:
                continue
            cb = _core(b.name)
            if len(cb) < 2:
                continue
            if ca == cb or (len(ca) >= 3 and gaps.similarity(ca, cb) >= 0.8):
                seen.add((a.pk, b.pk))
                out.append(f"{label(a)} '{a.name}'와 {label(b)} '{b.name}'이 겹침 — 하나로 합칠 것")
            elif cb in heads:
                seen.add((a.pk, b.pk))
                out.append(f"{label(a)} '{a.name}' 안에 '{heads[cb]}'이 있어 {label(b)} '{b.name}'과 겹침")
    return out


# ---------------------------------------------------------------- 자동 완성 (필수값 → 나머지 칸)

_INLINE_BULLET = re.compile(r"\s+(?=(?:ㅇ|[○￮❍◦•■□◯●])\s)")


def detail_blocks(detail: str, profile: "style.Profile", max_items: int = 20) -> list[str]:
    """다른 요구사항의 세부내용('· 항목 - 하위' 한 줄 = 항목 하나) → 문체 기준 글머리 묶음 목록.
    묶음 하나 = 항목 줄 + 그 아래 하위 줄 (체크 목록의 한 칸)"""
    blocks = []
    # 추출하면서 줄바꿈이 빠져 한 줄에 '○ 가 ㅇ 나 ㅇ 다'처럼 붙은 항목은 글머리 앞에서 나눔
    lines = [x for line in (detail or "").splitlines() for x in _INLINE_BULLET.split(line)]
    for line in lines:
        line = re.sub(r"^(?:[\s·•○◦❍■□￮◯●]|ㅇ(?=\s))+", "", line).strip()
        line = re.sub(r"\s*│.*$", "", line)
        if not line:
            continue
        parts = re.split(r"\s(?=[-・]\s)", line)
        rows = [f"{profile.bullet} {parts[0].strip()}"]
        rows += [f"  {profile.sub_bullet} {x.lstrip('-・ ').strip()}" for x in parts[1:] if x.strip("-・ ")]
        block = "\n".join(rows)
        if block not in blocks:
            blocks.append(block)
        if len(blocks) >= max_items:
            break
    return blocks


def restyle_detail(detail: str, profile: "style.Profile", max_items: int = 10) -> str:
    return "\n".join(detail_blocks(detail, profile, max_items))


# 이름에서 뺄 흔한 말 (이것만 맞는 항목은 찾지 않음)
_GENERIC = {"기능", "관리", "작성", "조회", "등록", "제공", "지원", "시스템", "서비스", "화면", "처리", "구축", "개선", "운영", "구현"}
_SECTION = re.compile(r"\s*\[([^\]]{2,40})\]\s*$")  # 항목 끝에 붙은 다음 묶음 제목 '[회의록 작성 지원 서비스]'


def _name_words(name: str) -> list[str]:
    return [w for w in dict.fromkeys(re.findall(r"[A-Za-z0-9]{2,}|[가-힣]{2,}", name or ""))]


MIN_BLOCK_SCORE = 0.45


def section_or_near(hits: list, h: tuple) -> bool:
    """점수 없는 항목은 점수 있는 항목과 3칸 안에 있을 때만 (같은 묶음의 앞뒤 항목)"""
    return any(abs(h[0] - o[0]) <= 3 for o in hits if o[1] > 0)


def similar_blocks(profile: "style.Profile", name: str, category: str = "", k: int = 4, per_req: int = 6) -> list[dict]:
    """이름이 달라도 세부내용 안에 같은 기능 항목이 있는 요구사항 → 그 항목들만.
    예: '회의록 작성' → 한국철도공사 SFR-013 '생성형 AI 공통 업무지원' 안의 '[회의록 작성 지원 서비스]' 묶음.
    점수: 항목 첫 줄에 이름의 낱말이 든 비율 (묶음 제목에만 있으면 절반), 같은 분류·같은 기관이면 조금 더"""
    words = _name_words(name)
    core = [w for w in words if w not in _GENERIC]
    if not core:
        return []
    idx = style._req_index(style._version())
    found = []
    for i, detail in enumerate(idx.details):
        if not detail or core[0] not in detail:
            continue
        _, rid, rname, title, org = idx.pool.sentences[i]
        if all(w in rname for w in core):
            continue  # 이름이 같은 요구사항은 이름 검색(similar_requirements)이 찾음
        section, hits = "", []
        for n, block in enumerate(detail_blocks(detail, profile, max_items=60)):
            lines = block.split("\n")
            m = _SECTION.search(lines[-1])
            if m:
                lines[-1] = lines[-1][:m.start()]
            head = re.sub(r"^\S+\s", "", lines[0])
            if re.fullmatch(r"\[[^\]]+\]", head.strip()):
                section = head.strip()[1:-1]
            else:
                body = " ".join(lines)
                if all(w in head for w in core):
                    # 첫 줄이 짧고 이름 낱말로 시작할수록 이 기능 자체를 말하는 항목 ('회의록 문서작성 기능 제공')
                    cover = sum(w in head for w in words) / len(words)
                    brevity = 1 if len(head) <= 30 else max(0.4, 30 / len(head))
                    lead = 1 if head.find(core[0]) <= 3 else 0.85
                    hits.append((n, round(0.9 * cover * brevity * lead, 2), "\n".join(lines).rstrip()))
                elif section and all(w in section for w in core):
                    hits.append((n, 0, "\n".join(lines).rstrip()))  # 같은 묶음('[회의록 작성 지원 서비스]')의 다른 항목
                elif all(w in body for w in core) and len(lines) > 1:
                    hits.append((n, 0, "\n".join(lines).rstrip()))  # 하위 줄에 나옴 (점수에는 넣지 않음)
            if m:
                section = m.group(1)
        best = max((h[1] for h in hits), default=0)
        if best >= MIN_BLOCK_SCORE:
            hits = [h for h in hits if h[1] > 0 or section_or_near(hits, h)]
            bonus = (0.1 if category and rid.upper().startswith(category) else 0) + \
                    (style.ORG_BONUS if profile.org and org == profile.org else 0)
            found.append({"req_id": rid, "name": rname, "title": title, "org": org, "score": best,
                          "rank": best + bonus, "part": True,
                          "items": [b for _, _, b in sorted(hits)[:per_req]]})
    found.sort(key=lambda c: -c["rank"])
    return found[:k]


AUTO_ITEMS = 10  # 이름만 넣었을 때 첫 후보에서 미리 넣는 항목 수


def autofill(category: str, name: str, actions: str = "", integrations: str = "", constraints: str = "",
             profile: "style.Profile | None" = None, field: str = "") -> dict:
    """필수값(분류·이름)과 입력한 내용으로 정의·산출정보·세부내용을 채움.
    세부내용: '하고 싶은 것'·제약·연계가 있으면 그 변환 문장, 없으면 표준 요구사항 사전(field 분야)의 공통 항목,
    사전에 없으면 이름이 비슷한 실제 요구사항(DB 전체)의 세부내용.
    candidates: 사전의 공통·선택 항목과 비슷한 요구사항의 세부내용 항목 목록 (화면에서 체크해 넣음, 사전이 앞)"""
    from types import SimpleNamespace

    from . import stdreq

    profile = profile or style.DEFAULT
    item = SimpleNamespace(category=category, name=name, actions=actions or "", integrations=integrations or "",
                           constraints=constraints or "")
    res = {
        "definition": default_definition(item, profile) if name else "",
        "output": profile.outputs.get(category) or DEFAULT_OUTPUT.get(category, ""),
        "detail": "", "converted": "", "untouched": [], "source": {"kind": "none"}, "candidates": [],
    }
    std_cands = []
    entry = stdreq.Index(field).find(name, category) if name and field else None
    if entry:
        title = f"표준 요구사항 사전 · {entry.field} {entry.n_orgs}개 기관" + f" · {entry.get_status_display()}"
        for optional, label in ((False, "공통 항목"), (True, "선택 항목")):
            blocks = stdreq.blocks(entry, profile, optional=optional)
            if blocks:
                std_cands.append({"kind": "std", "assist": "std", "req_id": label, "name": entry.name, "title": title,
                                  "org": "", "score": 1.0, "items": blocks})
    if name:
        cands = []
        for c in style.similar_requirements(profile, name, k=5):
            items = detail_blocks(c["detail"], profile)
            if items:
                same = bool(category and c["req_id"].upper().startswith(category))
                cands.append({"req_id": c["req_id"], "name": c["name"], "title": c["title"], "org": c["org"],
                              "score": c["score"], "rank": c["score"] + (0.1 if same else 0), "items": items})
        cands += similar_blocks(profile, name, category)
        # 같은 분류(SFR 등)를 앞에: 이름이 같아도 '회의록 작성'(품질 요구사항)보다 기능 요구사항 속 회의록 기능이 먼저
        cands.sort(key=lambda c: -c.pop("rank"))
        seen = set()  # 같은 요구사항이 여러 공고(재공고 등)에 실린 것은 하나만
        for c in cands:
            key = (c["name"], c["items"][0][:80])
            if key not in seen and len(res["candidates"]) < 6:
                seen.add(key)
                res["candidates"].append(c)
        res["candidates"] = std_cands + res["candidates"]
    if (item.actions + item.constraints + item.integrations).strip():
        res["converted"], res["untouched"] = suggest_detail(item, profile)
        res["detail"] = res["converted"]
        res["source"] = {"kind": "converted"}
    elif std_cands and std_cands[0]["req_id"] == "공통 항목":
        res["detail"] = "\n".join(std_cands[0]["items"][:AUTO_ITEMS])
        res["source"] = {"kind": "std", "name": entry.name, "n_orgs": entry.n_orgs, "field": entry.field,
                         "reviewed": entry.status == "reviewed", "status": entry.get_status_display()}
        if stdreq.useful_definition(entry):
            res["definition"] = stdreq.useful_definition(entry)
    elif similar := [c for c in res["candidates"] if c.get("kind") != "std"]:
        first = similar[0]
        res["detail"] = "\n".join(first["items"][:AUTO_ITEMS])
        res["source"] = {"kind": "similar", "req_id": first["req_id"], "name": first["name"], "title": first["title"],
                         "part": bool(first.get("part"))}
    return res


# ---------------------------------------------------------------- 세부내용 출처 (매핑 우선, 못 찾으면 AI)

def detail_source(detail: str, client: str = "", auto_kind: str = "", suggested: str = "") -> str:
    """저장할 세부내용이 어디서 왔는지 → models.Assist 값.
    client: 화면이 보낸 값 (AI 문장을 넣었으면 'ai', 비슷한 요구사항 항목을 체크했으면 'similar', 아니면 기존 값)
    auto_kind: 서버가 자동 완성으로 세부내용을 채웠을 때 그 출처 ('std'·'similar'·'converted')
    AI 문장이 하나라도 들어갔으면 'ai' 가 가장 먼저 (사람이 확인해야 하므로)"""
    if not (detail or "").strip():
        return ""
    if client == "ai":
        return "ai"
    if auto_kind in ("std", "similar", "converted"):
        return auto_kind
    if client in ("std", "similar", "converted", "manual"):
        return client
    if suggested and detail.strip() == suggested.strip():
        return "converted"
    return "manual"
