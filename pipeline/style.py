"""
문체 기준: 참고 제안요청서(또는 기관)의 요구사항 표에서 말투를 뽑아 초안에 적용 (외부 AI 없음)

- 분류 → 고유번호 접두어 (예: 기능 요구사항 → SFR 또는 FUN)
- 항목 이름 라벨 (요구사항 명칭 / 요구사항 이름 / 요구사항 명)
- 글머리 (상위 ○/￮/❍, 하위 -)
- 끝맺음 (~하여야 함 / ~해야 함 / ~할 것 / ~하여야 한다 / 명사형 '~ 제공')
- 자기 지칭 (발주기관 / 공사 / 공단 ...)
- 정의 문구 (분류별로 많이 쓰는 꼬리: '~ 개념 정의', '~ 및 유지보수' 등)
- 비슷한 문장 찾기: 참고 문서의 실제 문장을 문자 2-gram 유사도로 찾아 보여 줌

문체 기준 값(ref):  ""              기본 (행정안전부·과기정통부 작성 예시 문체)
                    "notice:<공고번호>"  공고 1건의 제안요청서
                    "org:<기관명>"   기관의 제안요청서 전체
"""
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache

from django.conf import settings

# ---------------------------------------------------------------- 분류

# 분류 이름 → 내부 분류 코드 (models.ReqCategory). 순서 중요: '인터페이스'를 '기능'보다 먼저
LABEL_TO_CODE = [
    (re.compile(r"인터페이스"), "SIR"), (re.compile(r"장비|구성"), "ECR"), (re.compile(r"성능"), "PER"),
    (re.compile(r"데이터"), "DAR"), (re.compile(r"테스트|시험"), "TER"), (re.compile(r"보안"), "SER"),
    (re.compile(r"품질"), "QUR"), (re.compile(r"제약"), "COR"), (re.compile(r"안전"), "SAR"),
    (re.compile(r"프로젝트\s*관리|관리\s*요구"), "PMR"), (re.compile(r"프로젝트\s*지원|지원\s*요구"), "PSR"),
    (re.compile(r"기능"), "SFR"),
]
DEFAULT_PREFIX = {"SFR": "SFR", "SIR": "SIR"}  # 나머지는 코드 그대로

BULLETS = "○￮❍◦•■□◯●"
SELF_TERMS = ["발주기관", "공사", "공단", "재단", "본원", "본사", "발주처", "기관"]
ENDINGS = ["하여야 함", "해야 함", "할 것", "하여야 한다", "명사형"]
ENDING_PATTERNS = [
    ("하여야 함", re.compile(r"(하여야|되어야|어야|여야|아야)\s?함$")),  # 아야: 받아야 함, 남아야 함
    ("해야 함", re.compile(r"(해야|돼야|와야|봐야)\s?함$")),
    ("할 것", re.compile(r"(할|될|을|ㄹ)\s?것$|토록 함$")),
    ("하여야 한다", re.compile(r"(하여야|해야|되어야|어야)\s?한다$")),
    ("명사형", re.compile(r"(제공|지원|구현|구축|적용|수행|관리|연계|가능|확보|처리|기능|포함|제시|반영|수립"
                         r"|저장|생성|조회|등록|수정|삭제|출력|발송|표시|검색|작성|입력|다운로드|업로드|전송|인증|승인"
                         r"|통보|기록|변경|설정|선택|연동|분석|집계|점검|백업|암호화|차단|자동화|제한|보관|공유)$")),
]
SYNONYMS = [("연계", "연동"), ("표출", "표시")]  # 같은 뜻의 단어 중 참고 문서가 더 많이 쓰는 쪽으로


def code_for_label(label: str) -> str:
    for pat, code in LABEL_TO_CODE:
        if pat.search(label or ""):
            return code
    return ""


@dataclass
class Profile:
    ref: str = ""
    title: str = "기본 (작성 예시 문체)"
    prefixes: dict = field(default_factory=dict)       # 분류 코드 → 고유번호 접두어
    name_label: str = "요구사항 명칭"
    bullet: str = "○"
    sub_bullet: str = "-"
    ending: str = "하여야 함"
    self_term: str = "발주기관"
    def_tails: dict = field(default_factory=dict)      # 분류 코드 → 정의 꼬리 문구
    prefer: dict = field(default_factory=dict)         # 동의어 치환 (연동 → 연계 등)
    stats: dict = field(default_factory=dict)          # 화면 표시용 근거
    pool: object = None                                # 비슷한 문장·요구사항 모음 (OrgPool, 기관별로 공유)
    outputs: dict = field(default_factory=dict)        # 분류 코드 → 가장 많이 쓴 산출정보
    pool_title: str = ""                               # 비슷한 문장을 찾는 범위 (화면 표시용)
    org: str = ""                                      # 문체 기준 제안요청서의 기관 (비슷한 요구사항 우선순위)
    n_docs: int = 0
    n_reqs: int = 0

    def prefix(self, code: str) -> str:
        return self.prefixes.get(code) or DEFAULT_PREFIX.get(code, code)

    def req_id(self, code: str, seq: int) -> str:
        return f"{self.prefix(code)}-{seq:03d}"


DEFAULT = Profile()


# ---------------------------------------------------------------- 문장 나누기

SPLIT = re.compile(r"\n+|\s(?=[-・※]\s)|\s(?=[" + BULLETS + r"]\s?)|(?<=함)\s+(?=\S)|(?<=것)\s+(?=\S)")


def sentences_of(detail: str) -> list[str]:
    out = []
    for s in SPLIT.split(detail or ""):
        s = re.sub(r"^[\s·\-・※" + BULLETS + r"]+", "", s)
        s = re.sub(r"\s*│.*$", "", s)  # 표 칸 경계 뒤 찌꺼기 ('│ ⑤' 등)
        s = re.sub(r"\s+", " ", s).strip()
        if 8 <= len(s) <= 220:
            out.append(s)
    return out


def ending_of(sentence: str) -> str:
    t = re.sub(r"[\s.)\]]+$", "", sentence)
    for name, pat in ENDING_PATTERNS:
        if pat.search(t):
            return name
    return ""


# ---------------------------------------------------------------- 프로필 만들기

def choices() -> list[tuple[str, str]]:
    """문체 기준 선택지: 기관 전체(제안요청서 2건 이상) + 요구사항 20개 이상인 제안요청서"""
    from django.db.models import Count

    from .models import Notice, Requirement

    out = [("", "기본 (작성 예시 문체: ~하여야 함)")]
    orgs = (Requirement.objects.filter(document__duplicate_of__isnull=True)
            .values("document__notice__demand_org").annotate(n=Count("document__notice", distinct=True))
            .filter(n__gte=2).order_by("-n"))
    for o in orgs:
        name = o["document__notice__demand_org"]
        if name:
            out.append((f"org:{name}", f"{name} 제안요청서 전체 ({o['n']}건)"))
    notices = (Notice.objects.annotate(n=Count("documents__requirements")).filter(n__gte=20)
               .order_by("-posted"))
    for n in notices:
        out.append((f"notice:{n.notice_no}", f"{n.demand_org or n.org} · {n.title} ({n.posted:%Y-%m}, 요구사항 {n.n}개)"))
    return out


def doc_format(raw: str) -> dict:
    """제안요청서 원문에서 요구사항 표 양식: 이름 칸 라벨, 글머리, 하위 글머리 (못 찾으면 빈 값)"""
    labels = Counter({lab: len(re.findall(re.escape(lab) + r"\s*│", raw))
                      for lab in ("요구사항 명칭", "요구사항 이름", "요구사항 명")})
    rows = [l for l in raw.splitlines() if "고유번호" in l or "세부" in l]
    bullets = Counter(m for l in rows for m in re.findall(r"(?:^|\s)([" + BULLETS + r"])", l))
    subs = Counter(m for l in rows for m in re.findall(r"\s([-・])\s", l))
    return {
        "name_label": labels.most_common(1)[0][0] if labels.most_common(1)[0][1] else "",
        "bullet": bullets.most_common(1)[0][0] if bullets else "",
        "sub_bullet": subs.most_common(1)[0][0] if subs else "",
        "bullets": bullets,
    }


def _requirements(ref: str):
    from django.db.models import Count

    from .models import Notice, Requirement

    # 문서 본문(text)은 요구사항마다 다시 읽지 않도록 빼고, 문서별로 한 번만 읽음 (_build)
    qs = (Requirement.objects.filter(document__duplicate_of__isnull=True).select_related("document__notice")
          .defer("document__text", "document__notice__raw"))
    if ref.startswith("notice:"):
        n = (Notice.objects.filter(notice_no=ref.split(":", 1)[1]).annotate(n=Count("documents__requirements"))
             .order_by("-n").first())
        return (n.title if n else ""), qs.filter(document__notice=n) if n else qs.none()
    if ref.startswith("org:"):
        org = ref.split(":", 1)[1]
        return f"{org} 제안요청서 전체", qs.filter(document__notice__demand_org=org)
    return "", qs.none()


def _version() -> tuple:
    from .models import Requirement
    return (Requirement.objects.count(), Requirement.objects.order_by("-pk").values_list("pk", flat=True).first())


def get(ref: str | None = None) -> Profile:
    """문체 기준 프로필 (요구사항이 바뀌면 다시 계산)"""
    ref = settings.STYLE_REF if ref is None else ref
    if not ref:
        return DEFAULT
    return _build(ref, _version())


@lru_cache(maxsize=4)
def _build(ref: str, _ver) -> Profile:
    title, reqs = _requirements(ref)
    reqs = list(reqs)
    if not reqs:
        return DEFAULT
    p = Profile(ref=ref, title=title, n_reqs=len(reqs))
    from .models import Document

    doc_ids = {r.document_id for r in reqs}
    p.n_docs = len(doc_ids)

    # 분류 → 접두어 (다수결)
    votes = {}
    for r in reqs:
        code = code_for_label(r.category) or code_for_label(_PREFIX_LABEL.get(r.req_id[:3], ""))
        prefix = re.match(r"[A-Za-z]+", r.req_id or "")
        if code and prefix:
            votes.setdefault(code, Counter())[prefix.group(0).upper()] += 1
    p.prefixes = {c: v.most_common(1)[0][0] for c, v in votes.items()}

    # 원문에서: 라벨, 글머리, 자기 지칭
    raw = "\n".join(Document.objects.filter(pk__in=doc_ids).exclude(text="").values_list("text", flat=True))
    fmt = doc_format(raw)
    p.name_label = fmt["name_label"] or p.name_label
    p.bullet = fmt["bullet"] or p.bullet
    p.sub_bullet = fmt["sub_bullet"] or p.sub_bullet
    bullets = fmt["bullets"]
    selfs = Counter()
    for t in SELF_TERMS:
        # 낱말 앞이 끊긴 경우만 ('발주기관'을 '기관'으로 세지 않게)
        selfs[t] = len(re.findall(r"(?<![가-힣])" + t + r"(?:와|과|의|에서|가|는|에|이)\s?(?:협의|승인|요구|요청|지정|제공|확인|제시|검토)", raw))
    if selfs.most_common(1)[0][1]:
        p.self_term = selfs.most_common(1)[0][0]

    # 끝맺음, 동의어 (참고 문서 기준)
    ends = Counter()
    words = Counter()
    for r in reqs:
        for s in sentences_of(r.detail):
            e = ending_of(s)
            if e:
                ends[e] += 1
        words.update(re.findall(r"[가-힣]+", r.detail))
    # 비슷한 문장 모음: 공고 1건이 기준이면 같은 기관의 제안요청서 전체에서 찾음 (말투는 그 1건 기준)
    org = reqs[0].document.notice.demand_org
    p.org = org
    p.pool = _pool(f"org:{org}" if org else ref, _ver)
    p.pool_title = p.pool.title

    # 분류별로 가장 많이 쓴 산출정보 (표 칸 경계 '│' 뒤 찌꺼기는 버림)
    outs = {}
    for r in reqs:
        code = code_for_label(r.category)
        out = re.sub(r"\s*│.*$", "", re.sub(r"\s+", " ", r.output or "")).strip(" •·-")
        if code and out:
            outs.setdefault(code, Counter())[re.sub(r"\s+", " ", out)] += 1
    p.outputs = {code: c.most_common(1)[0][0] for code, c in outs.items()}
    if ends:
        p.ending = ends.most_common(1)[0][0]
    for a, b in SYNONYMS:
        na = sum(v for w, v in words.items() if a in w)
        nb = sum(v for w, v in words.items() if b in w)
        if na > nb * 2:
            p.prefer[b] = a
        elif nb > na * 2:
            p.prefer[a] = b

    # 정의 꼬리 문구 (분류별로 절반 이상이 같은 꼬리를 쓰면 채택)
    tails = {}
    for r in reqs:
        code = code_for_label(r.category)
        d, n = (r.definition or "").strip(), (r.name or "").strip()
        if code and n and d.startswith(n) and len(d) > len(n):
            tails.setdefault(code, Counter())[d[len(n):].strip()] += 1
        elif code:
            tails.setdefault(code, Counter())[""] += 1
    for code, c in tails.items():
        tail, k = c.most_common(1)[0]
        if tail and k >= max(3, sum(c.values()) / 2):
            p.def_tails[code] = tail

    total = sum(ends.values()) or 1
    p.stats = {
        "끝맺음": [(e, round(n * 100 / total)) for e, n in ends.most_common(4)],
        "글머리": "".join(b for b, _ in bullets.most_common(3)),
        "자기 지칭": [(t, n) for t, n in selfs.most_common(3) if n],
    }
    return p


_PREFIX_LABEL = {"FUN": "기능", "SFR": "기능", "INR": "인터페이스", "SIR": "인터페이스", "SAR": "안전"}


# ---------------------------------------------------------------- 비슷한 문장 찾기 (문자 2-gram TF-IDF)

def _grams(s: str) -> Counter:
    t = re.sub(r"[^0-9A-Za-z가-힣]", "", s)
    return Counter(t[i:i + 2] for i in range(len(t) - 1))


class Pool:
    """비슷한 문장 찾기용 문장 모음 + 역색인 (2-gram → [(문장 번호, 가중치)])"""

    def __init__(self, sentences: list, title: str = ""):
        self.sentences, self.title = sentences, title
        df = Counter()
        grams = []
        for s, *_ in sentences:
            g = _grams(s)
            grams.append(g)
            df.update(g.keys())
        n = len(grams) or 1
        self.idf = {g: math.log((n + 1) / (c + 1)) + 1 for g, c in df.items()}
        self.norm, self.post = [], {}
        for i, g in enumerate(grams):
            w = {k: v * self.idf[k] for k, v in g.items()}
            self.norm.append(math.sqrt(sum(x * x for x in w.values())) or 1)
            for k, v in w.items():
                self.post.setdefault(k, []).append((i, v))


    def search(self, text: str, k: int = 3, min_score: float = 0.2) -> list[tuple[float, int]]:
        """[(점수, 번호)] 높은 순"""
        if not self.sentences or not (text or "").strip():
            return []
        q = {g: v * self.idf.get(g, 0) for g, v in _grams(text).items()}
        qn = math.sqrt(sum(x * x for x in q.values())) or 1
        acc = Counter()
        for g, qv in q.items():
            for i, v in self.post.get(g, ()):
                acc[i] += qv * v
        scored = sorted(((dot / (qn * self.norm[i]), i) for i, dot in acc.items()), reverse=True)
        return [(round(sc, 2), i) for sc, i in scored if sc >= min_score][: k * 3]


EMPTY_POOL = Pool([])


class OrgPool:
    """기관(또는 공고) 범위의 문장 모음"""

    def __init__(self, reqs: list, title: str):
        self.title = title
        self.sent = Pool([(s, r.req_id, r.name, r.document.notice.title) for r in reqs for s in sentences_of(r.detail)])


class ReqIndex:
    """DB 전체 요구사항을 이름·정의로 찾기 (세부내용 후보용, 문장 단위보다 가벼움)
    rows: (req_id, name, definition, detail, 공고 제목, 수요기관, 기관)"""

    def __init__(self, rows: list):
        self.pool = Pool([(f"{name} {definition}", rid, name, title, demand_org or org)
                          for rid, name, definition, _detail, title, demand_org, org in rows])
        self.details = [r[3] for r in rows]


@lru_cache(maxsize=1)
def _req_index(_ver) -> ReqIndex:
    # 요구사항 6만 개를 모델 객체로 만들면 16초쯤 걸려서, 필요한 칸만 튜플로 읽음 (약 1~2초)
    from .models import Requirement
    rows = (Requirement.objects.filter(document__duplicate_of__isnull=True)
            .values_list("req_id", "name", "definition", "detail", "document__notice__title",
                         "document__notice__demand_org", "document__notice__org"))
    return ReqIndex(list(rows))


def warm_req_index():
    """서버를 켤 때 미리 만들어 둠 (첫 요구사항 화면의 자동 채우기가 기다리지 않게)"""
    _req_index(_version())


@lru_cache(maxsize=2)
def _pool(scope: str, _ver) -> OrgPool:
    """범위(org:기관 / notice:공고번호)의 모음. 같은 기관의 공고들이 하나를 함께 씀"""
    title, reqs = _requirements(scope)
    reqs = list(reqs)
    n_docs = len({r.document_id for r in reqs})
    return OrgPool(reqs, f"{scope.split(':', 1)[1]} 제안요청서 {n_docs}건" if scope.startswith("org:") else title)


def similar(p: Profile, text: str, k: int = 3, min_score: float = 0.2) -> list[dict]:
    """비슷한 실제 문장"""
    pool = p.pool.sent if p.pool else EMPTY_POOL
    out, seen = [], set()
    for score, i in pool.search(text, k, min_score):
        s, rid, name, title = pool.sentences[i]
        if s in seen:
            continue
        seen.add(s)
        out.append({"sentence": s, "req_id": rid, "name": name, "title": title, "score": score})
        if len(out) >= k:
            break
    return out


ORG_BONUS = 0.05  # 문체 기준과 같은 기관의 요구사항을 조금 앞에


def similar_requirements(p: Profile, text: str, k: int = 3, min_score: float = 0.35) -> list[dict]:
    """이름·정의가 비슷한 실제 요구사항 (DB 전체, 세부내용 포함). 문체 기준 기관 것을 조금 앞에"""
    idx = _req_index(_version())
    hits = []
    for score, i in idx.pool.search(text, k * 3, min_score):
        _, rid, name, title, org = idx.pool.sentences[i]
        hits.append((score + (ORG_BONUS if p.org and org == p.org else 0), score, i))
    out, seen = [], set()
    for _, score, i in sorted(hits, reverse=True):
        _, rid, name, title, org = idx.pool.sentences[i]
        detail = idx.details[i]
        if not detail.strip() or (name, detail[:80]) in seen:
            continue
        seen.add((name, detail[:80]))
        out.append({"req_id": rid, "name": name, "title": title, "org": org, "score": score, "detail": detail})
        if len(out) >= k:
            break
    return out
