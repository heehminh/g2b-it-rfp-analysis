"""제안요청서 전체 양식: 표준 양식, 올린 제안요청서에서 목차 떼기, 초안으로 장(章) 채우기.

장의 종류 (kind)
- overview: 사업 개요. 초안의 기본정보(Draft.meta)로 새로 씀
- requirements: 요구사항. 초안의 요구사항 표로 새로 씀
- keep: 양식으로 고른 제안요청서의 원문 그대로 (보안·평가·제안서 작성 요령 등 공통 조항)
- guide: 표준 양식의 빈 장. '작성방법'만 있고 사람이 채움

올린 제안요청서는 개요·요구사항만 새로 쓰고 나머지 장은 원문을 그대로 둔다.
원문의 옛 사업명·기관명은 바로 바꾸지 않고, 초안 화면에서 바꿀 곳을 하나씩 보며 바꾸거나 건너뛴다 (name_spots).
"""
import json
import re
from functools import lru_cache
from pathlib import Path

from .docs import layout

ROMAN = "ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ"

# 사업 개요 안의 절: (meta 키, 제목, 비었을 때 작성방법)
OVERVIEW_PARTS = [
    ("background", "추진 배경 및 필요성", "사업을 하게 된 배경(현행 시스템의 문제, 제도 변화, 노후화 등)과 지금 해야 하는 이유를 적습니다."),
    ("goal", "사업 목표", "사업이 끝났을 때 달라지는 모습을 2~5개 항목으로 적습니다. 가능하면 측정할 수 있는 목표(처리 시간, 이용률 등)로 적습니다."),
    ("scope", "사업 범위", "구축·개선할 업무 시스템과 기능, 데이터 이관, 장비·SW 도입, 교육 등 사업자가 해야 할 일의 범위를 적습니다."),
    ("schedule", "추진 일정", "분석·설계·구현·시험·안정화 단계별 기간 또는 주요 일정(착수, 중간보고, 완료)을 적습니다."),
    ("effect", "기대 효과", "업무 효율, 비용 절감, 대국민 서비스 개선 등 사업으로 얻는 효과를 정성·정량으로 적습니다."),
]
BASIC = [("title", "사업명"), ("period", "사업기간"), ("budget", "사업예산"), ("contract_method", "계약방식"),
         ("org", "발주기관")]

# 표준 양식(기본 양식): 사업유형마다 철도공사 제안요청서(2026)에서 기관·사업 고유 내용을 지운 양식 (manage.py build_main_template)
# - 구축 양식(construct.json): 업무시스템 통합 구축 용역 → 신규 구축·고도화·유지보수·운영, 사업유형을 모를 때
# - 컨설팅 양식(main.json): 정보화 컨설팅 용역 → ISP·컨설팅
# 옛 표준 양식(2022, standard.json)은 STANDARD_2022_PATH.
# 개요·요구사항은 초안으로 채우고, 나머지 장(보안·입찰 안내·작성 요령·평가·서식)은 공통 문구에 자리표시({발주기관} 등)를 채움
TEMPLATE_PATH = Path(__file__).parent / "rfp_template" / "main.json"
CONSTRUCT_PATH = Path(__file__).parent / "rfp_template" / "construct.json"
STANDARD_2022_PATH = Path(__file__).parent / "rfp_template" / "standard.json"
TEMPLATES = {"construct": CONSTRUCT_PATH, "consult": TEMPLATE_PATH}
TEMPLATE_LABELS = {"construct": "구축 양식", "consult": "컨설팅 양식"}
TEMPLATE_SOURCES = {"construct": "공공기관 업무시스템 통합 구축 용역 제안요청서(2026)",
                    "consult": "공공기관 정보화 컨설팅 용역 제안요청서(2026)"}


def template_kind(biz_type: str = "") -> str:
    """사업유형 → 표준 양식 종류. ISP·컨설팅만 컨설팅 양식, 나머지(모를 때 포함)는 구축 양식"""
    return "consult" if biz_type == "ISP·컨설팅" else "construct"


@lru_cache(maxsize=2)
def _standard_chapters(kind: str = "construct") -> tuple:
    data = json.loads(TEMPLATES[kind].read_text(encoding="utf-8"))
    return tuple((c["title"], c["kind"], c.get("body", "")) for c in data["chapters"])


KIND_LABELS = {"overview": "새로 씀 (기본정보)", "requirements": "새로 씀 (요구사항)", "keep": "원문 유지",
               "common": "공통 양식", "guide": "작성 필요"}

# 'Ⅰ. 사업개요', 'Ⅰ 사업개요', '│ Ⅰ │ │ 사업개요'(표 칸으로 그린 제목), 'IV. 제안요청 내용'(로마자는 점·칸이 있을 때만)
_ROMAN_HEAD = re.compile(r"^\s*(?:│\s*)*(?:([" + ROMAN + r"])\s*[.．]?|([IVX]{1,4})\s*(?:[.．]|│))\s*(?:│\s*)*"
                         r"([^\s│].{0,40}?)\s*(?:│\s*)*$")
_CHAPTER_HEAD = re.compile(r"^\s*(?:│\s*)*제\s*(\d{1,2})\s*장\s*(?:│\s*)*([^\s│].{0,40}?)\s*(?:│\s*)*$")
_PAGE_NO = re.compile(r"[\s.·…]*\d{1,3}$")   # 목차 줄 끝의 쪽 번호

_OVERVIEW_WORDS = ("개요", "사업안내", "추진배경", "사업일반", "개관", "사업소개")
_OVERVIEW_TITLES = ("일반사항", "배경", "목적")   # 장 제목 전체가 이것일 때만 ('제안 일반사항'은 개요가 아님)
_REQ_WORDS = ("제안요청내용", "제안요청내역", "제안요청사항", "요구사항", "과업내용", "과업범위", "과업지시", "제안요청세부내용",
              "제안요건", "제안요청범위", "사업세부", "세부사업", "과업세부", "사업수행세부", "사업추진내용", "기능요건")


_REQ_TITLE = re.compile(r"^(?:제안|과업|상세)?요구사항")              # '요구사항'·'상세 요구사항' 장
_REQ_MAIN = re.compile(r"제안요청(?:내용|내역|사항|세부내용)")           # '제안요청 내용' 장


def _req_rank(title: str) -> int:
    """요구사항 장 후보끼리 고를 때의 순위 (작을수록 먼저): 0 '요구사항'·'상세 요구사항' / 1 '제안요청 내용' /
    2 '과업내용'·'보안 요구사항' 등 / 3 '과업범위'·'제안요건'처럼 범위만 말하는 제목.
    '제안요청 내용'과 '상세 요구사항'이 둘 다 장이면 요구사항 표(총괄표·상세)는 '상세 요구사항' 쪽에 있음"""
    t = re.sub(r"\s+", "", title)
    if _REQ_TITLE.search(t):
        return 0
    if _REQ_MAIN.search(t):
        return 1
    if any(w in t for w in ("요구사항", "과업내용", "과업지시")):
        return 2
    return 3


def kind_of(title: str) -> str:
    t = re.sub(r"\s+", "", title)
    if any(w in t for w in _REQ_WORDS):
        return "requirements"
    if any(w in t for w in _OVERVIEW_WORDS) or t in _OVERVIEW_TITLES:
        return "overview"
    return "keep"


_ARABIC_HEAD = re.compile(r"^\s*(?:│\s*)*(\d{1,2})\s*[.．]?\s*(?:│\s*)*([^\s│\d].{0,40}?)\s*(?:│\s*)*$")
# '제1조(목적) 본 사업은 …' 처럼 조(條)로 장을 나눈 짧은 제안요청서. 제목 = 괄호 안 (뒤에 본문이 이어져도 됨)
_ARTICLE_HEAD = re.compile(r"^\s*(?:│\s*)*제\s*(\d{1,2})\s*조\s*[(（]\s*([^()（）]{2,30}?)\s*[)）]")
# PDF(pypdf) 글에서 입체 글씨(그림자 여러 겹)가 되풀이된 제목: 'Ⅰ 일반사항일반사항일반사항   일반사항' → 'Ⅰ 일반사항'
_REPEAT = re.compile(r"([가-힣][가-힣 ]{1,29}?)\1{2,}(?:\s*\1(?![가-힣]))?")
_REPEAT_WORD = re.compile(r"([가-힣]+)(?:\s+\1){2,}")             # 낱말마다 번갈아: '사업 사업 사업 안내안내안내사업 안내'
_DOUBLED = re.compile(r"^(\s*\S+\s+)(.{2,30}?)\s*\2\s*$")          # 그러고 나서 제목이 두 번: 'Ⅰ 사업 안내사업 안내'


def _unrepeat(line: str) -> str:
    """pypdf 가 입체 글씨를 되풀이해 뽑은 줄을 한 번으로. 되풀이가 없던 줄은 그대로 (_DOUBLED 는 고친 줄에만)"""
    s = _REPEAT.sub(r"\1", _REPEAT_WORD.sub(r"\1", line))
    return _DOUBLED.sub(r"\1\2", s) if s != line else line
# 장 제목 뒤 설명: '3. 사업 개요 및 범위 : 과업지시서 참고' → '사업 개요 및 범위'
_COLON_TAIL = re.compile(r"\s*[:：].*$")


def _title_ok(title: str) -> bool:
    plain = re.sub(r"\s+", "", title)
    return (2 <= len(plain) <= 30 and bool(re.match(r"[가-힣A-Za-z]", plain)) and bool(re.search(r"[가-힣]", title))
            and not re.search(r"[:：]", title))


def _score(titles) -> tuple[int, int]:
    """장 목록이 그럴듯한 정도: (개요·요구사항 장이 있는 수, 장 수)"""
    titles = list(titles)
    kinds = {kind_of(t) for t in titles}
    return ("overview" in kinds) + ("requirements" in kinds), len(titles)


def _heads(lines: list[str]) -> list[tuple[int, str]]:
    """장 제목 줄 [(줄 번호, 제목)]. 로마 숫자·'제N장' 제목을 먼저 보고, 3개가 안 되면 아라비아 숫자 장 번호
    (1, 2, 3 … 으로 이어지는 것만. '1. 사업명'·'4. 사업 목적' 같은 절 번호가 끼지 않게)"""
    # 표 줄('[[표]]…')은 '│ 칸 │' 글로 보고 찾음 (제목을 표 칸에 넣는 문서가 많음)
    lines = [_unrepeat(layout.flat(x)) for x in lines]
    # 로마 숫자 장과 '제N장'은 따로 모아 한 체계만 씀 (본문은 로마 숫자, 붙임의 계약 특수조건은 '제1장 총칙'인 문서가 있음)
    systems = ([], [])
    for i, line in enumerate(lines):
        for heads, pat in zip(systems, (_ROMAN_HEAD, _CHAPTER_HEAD)):
            m = pat.match(line)
            if m:
                title = _PAGE_NO.sub("", m.group(m.lastindex)).strip()
                if _title_ok(title):
                    heads.append((i, title))
                break
    ok = [h for h in systems if len(h) >= 3]
    # 둘 다 3개 이상이면 개요·요구사항을 더 담은 쪽, 같으면 로마 숫자 (둘 다 모자라면 예전처럼 합쳐서 봄)
    heads = (max(ok, key=lambda h: _score(t for _, t in h)[0]) if ok
             else sorted(systems[0] + systems[1]))
    if len(heads) >= 3 and _score(t for _, t in heads)[0] == 2:
        return heads
    cands = []   # (줄, 번호, 제목, ':' 뒤를 잘랐나)
    for i, line in enumerate(lines):
        m = _ARABIC_HEAD.match(line)
        if m and int(m.group(1)) <= 15:
            title = _PAGE_NO.sub("", m.group(2)).strip()
            if _title_ok(title):
                cands.append((i, int(m.group(1)), title, False))
            elif _title_ok(cut := _COLON_TAIL.sub("", title)):
                cands.append((i, int(m.group(1)), cut, True))
    best, best_score = _arabic_chain([c for c in cands if not c[3]])
    # ':' 뒤를 자른 제목도 넣어 본 것은 개요·요구사항 장을 더 담을 때만 (먼저 나온 '2. 사업기간 : …' 항목이
    # 뒤의 진짜 '2. 요구사항' 장 자리를 차지하면 더 나빠지므로, 전과 같은 ':' 없는 장 목록을 먼저 봄)
    colon, colon_score = _arabic_chain(cands)
    if colon_score[:1] > best_score[:1] or (len(best) < 3 <= len(colon)):
        best, best_score = colon, colon_score
    # 로마 숫자 제목이 3개 이상이고 아라비아 숫자 장보다 못하지 않으면 로마 숫자 (별지 표의 'Ⅰ. 자격의 적정성' 같은 것만
    # 잡혔으면 아라비아 숫자 장이 개요·요구사항을 더 많이 담음)
    if len(heads) >= 3 and _score(t for _, t in heads) >= best_score[:1] + (0,):
        found = heads
    else:
        found = [(i, t) for i, _, t in best] or heads
    # 장 번호가 글에 없는 문서(한글 문단 자동 번호)는 목차의 장 제목을 본문에서 찾음. 번호로 찾은 것보다 나을 때만
    toc = _toc_heads(lines)
    if len(toc) >= 3 and (len(found) < 3 or _score(t for _, t in toc)[0] > _score(t for _, t in found)[0]):
        return toc
    if len(found) < 3:   # 그래도 없으면 '제1조(목적)', '제2조(…)' … (붙임 계약 조항의 조는 다른 장이 있으면 쓰지 않음)
        arts = _article_heads(lines)
        if len(arts) >= 3:
            return arts
    return found


def _arabic_chain(cands: list[tuple]) -> tuple[list[tuple], tuple]:
    """아라비아 숫자 후보 [(줄, 번호, 제목, ':' 뒤를 잘랐나)] → 1, 2, 3 … 으로 이어지는 가장 그럴듯한 장 목록과 점수"""
    best, best_score = [], (0, 0, 0)
    for k, c0 in enumerate(cands):
        if c0[1] != 1:
            continue
        chain = [c0]
        for c in cands[k + 1:]:
            if c[1] == chain[-1][1] + 1:
                chain.append(c)
        # ':' 뒤를 자른 제목은 다음 번호가 ':' 없는 제목으로 이어질 때만 장 ('3. 사업 개요 및 범위 : 과업지시서 참고').
        # '1. 사업명 : …', '2. 사업기간 : …' 처럼 항목이 이어진 것은 장이 아님 (P2-2 에서 자르기만 했더니 이것이 장으로 잡혔음)
        for j, c in enumerate(chain):
            if c[3] and not (j + 1 < len(chain) and not chain[j + 1][3]):
                chain = chain[:j]
                break
        chain = [c[:3] for c in chain]
        # 같은 점수면 장 사이 간격(줄 수)이 가장 좁은 곳이 넓은 쪽: 목차 쪽 번호 줄(한 줄씩 붙어 있음)보다 본문 장 제목
        gap = min((b[0] - a[0] for a, b in zip(chain, chain[1:])), default=0)
        score = (*_score(t for _, _, t in chain), gap)
        if len(chain) >= 3 and score > best_score:
            best, best_score = chain, score
    return best, best_score


def _article_heads(lines: list[str]) -> list[tuple[int, str]]:
    """'제1조(목적)'부터 번호가 1씩 이어지는 조 제목 [(줄 번호, 괄호 안 제목)]"""
    out = []
    for i, line in enumerate(lines):
        m = _ARTICLE_HEAD.match(line)
        if m and int(m.group(1)) == len(out) + 1 and _title_ok(m.group(2)):
            out.append((i, m.group(2).strip()))
    return out


# 목차 항목: 'Ⅰ. 사업 개요 1', '1. 사업 개요\t4' (제목 뒤 쪽 번호가 있는 것만. 한 줄(표 칸)에 여러 항목이 이어진 목차가 많음)
_TOC_ENTRY = re.compile(r"(?:^|(?<=[\s│]))([" + ROMAN + r"]|\d{1,2})\s*[.．]\s*([^\d\s│][^\t│]*?)\s*[·….\s]*\d{1,3}(?=[\s│]|$)")
# PDF(pypdf) 목차는 번호가 제목 뒤로 뽑힘: '사업개요 . Ⅰ ········ 1', ' 제안 요청 내용. Ⅲ ····· 5' (쪽 번호가 잘리기도 함)
_TOC_ENTRY_REV = re.compile(r"^\s*([^\d\s│·.][^\t│·]*?)\s*[.．]\s*([" + ROMAN + r"])\s*[·…]{3,}\s*\d{0,3}\s*$")
_TOC_WORD = re.compile(r"^\s*(?:│\s*)*목\s*차\s*(?:│\s*)*$")
_LEAD_NO = re.compile(r"^(?:[" + ROMAN + r"]|[IVX]{1,4}|\d{1,2}|제\d{1,2}장)[.．]?")


def _key(s: str) -> str:
    return _LEAD_NO.sub("", re.sub(r"[\s│]+", "", s))


def _toc_heads(lines: list[str]) -> list[tuple[int, str]]:
    """목차에서 장 제목(맨 윗단계 번호: 로마 숫자가 3개 이상이면 로마 숫자, 아니면 1, 2, 3 …)을 읽고, 목차 뒤 본문에서
    번호 없이 제목만 있는 줄('사업 개요', '│ 사업 개요', '│ │ 1. │ │ 사업개요')을 차례로 찾음"""
    at = next((i for i, x in enumerate(lines[:300]) if _TOC_WORD.match(x)), None)
    if at is None:
        return []
    entries, last = [], at
    for i in range(max(0, at - 2), min(len(lines), at + 40)):
        got = [(m.group(1), m.group(2).strip()) for m in _TOC_ENTRY.finditer(lines[i])]
        if not got and (m := _TOC_ENTRY_REV.match(lines[i])):
            got = [(m.group(2), m.group(1).strip())]
        if got:
            entries += got
            last = i
    roman = [(ROMAN.index(n) + 1, t) for n, t in entries if n in ROMAN]
    arabic = [(int(n), t) for n, t in entries if n.isdigit()]
    chain = []
    for n, t in (roman if len(roman) >= 3 else arabic):
        if n == len(chain) + 1 and _title_ok(t):
            chain.append(t)
    if len(chain) < 3:
        return []
    heads, k = [], last + 1
    for title in chain:
        want = _key(title)
        hit = next((i for i in range(k, len(lines)) if _key(lines[i]) == want), None)
        if hit is not None:
            heads.append((hit, title))
            k = hit + 1
    return heads if len(heads) >= 3 else []


_TOC_LINE = re.compile(r"[·…]{3}|\.{4}|[\t ]\d{1,3}\s*$")


def _toc_like(body: str) -> bool:
    """본문 줄의 반 이상이 목차 줄('1. 사업명········· 3')이면 목차 (목차에 절까지 실려 200자가 넘는 경우)"""
    rows = [x for x in body.splitlines() if x.strip()]
    return bool(rows) and sum(bool(_TOC_LINE.search(x)) for x in rows) * 2 >= len(rows)


def outline(text: str) -> list[dict]:
    """추출한 제안요청서 글 → 장 목록 [{title, kind, body}]. 'Ⅰ. 사업개요'·'제1장 …'·'1. 사업 개요' 같은 한 줄 제목으로 나눔.
    목차 쪽의 제목(본문이 거의 없고 뒤에 같은 제목이 또 나옴)은 버림. 첫 장 앞의 표지·목차도 버림"""
    lines = (text or "").splitlines()
    heads = _heads(lines)
    chapters = []
    for k, (i, title) in enumerate(heads):
        stop = heads[k + 1][0] if k + 1 < len(heads) else len(lines)
        chapters.append({"title": title, "body": "\n".join(x.rstrip() for x in lines[i + 1:stop]).strip()})
    out = []
    for i, c in enumerate(chapters):
        key = re.sub(r"\s+", "", c["title"])
        later = any(re.sub(r"\s+", "", d["title"]) == key for d in chapters[i + 1:])
        if later and (len(c["body"]) < 200 or _toc_like(c["body"])):
            continue   # 목차에 실린 제목
        out.append({"title": c["title"], "kind": kind_of(c["title"]), "body": c["body"]})
    # 개요·요구사항 장이 여러 개로 잡히면 (예: 'Ⅱ. 제안요청 개요'와 'Ⅰ. 사업개요') 하나만 새로 쓰고 나머지는 원문.
    # 개요는 첫 것, 요구사항은 제목이 가장 분명한 것 ('Ⅱ. 과업범위'·'Ⅳ. 요구사항'이면 요구사항 — 과업범위를 새로 쓰면
    # 원문 유지된 요구사항 장의 옛 요구사항이 새 요구사항과 함께 두 번 나옴)
    for kind, rank in (("overview", lambda s: 0), ("requirements", lambda s: _req_rank(s["title"]))):
        found = [s for s in out if s["kind"] == kind]
        best = min(found, key=rank, default=None)
        for s in found:
            if s is not best:
                s["kind"] = "keep"
    return out


def from_document(text: str, biz_type: str = "") -> tuple[list[dict], dict]:
    """양식 문서 → 초안에 저장할 장 목록과 알림 정보. 원문 유지 장은 글 그대로 (옛 이름은 name_spots 로 하나씩 바꿈).
    목차를 못 찾으면 사업유형의 표준 양식"""
    secs = outline(text)
    if len(secs) < 3:
        return standard(biz_type), {"fallback": True}
    # 개요·요구사항 장이 없으면 표준 위치(맨 앞, 개요 다음)에 넣음
    if not any(s["kind"] == "overview" for s in secs):
        secs.insert(0, {"title": "사업 개요", "kind": "overview", "body": ""})
    if not any(s["kind"] == "requirements" for s in secs):
        at = next(i for i, s in enumerate(secs) if s["kind"] == "overview") + 1
        secs.insert(at, {"title": "제안 요청 내용", "kind": "requirements", "body": ""})
    for s in secs:
        if s["kind"] != "keep":
            s["body"] = ""   # 새로 쓰는 장의 원문은 저장하지 않음
    return secs, {"fallback": False}


# ---------------------------------------------------------------- 옛 이름 하나씩 바꾸기
# 바꿀 곳의 주소(key): [장 번호, 줄 번호, 칸 번호(표가 아니면 -1), 글자 위치, 옛 값]
# 건너뛸 것(skips): 주소 목록이면 그 한 곳, 글(옛 값)이면 그 이름이 나오는 곳 전부 ('이 이름은 바꾸지 않기')

def rename_pairs(pairs) -> list[tuple[str, str]]:
    """[(옛 값, 새 값)] 정리: 빈 값·같은 값 빼고, 옛 값이 어느 새 값 안에 들어 있으면 뺌(바꾼 글이 또 걸리지 않게).
    옛 값이 같으면 앞의 것. 긴 옛 값부터 ('한국철도공사'를 '철도공사'보다 먼저)"""
    pairs = [((o or "").strip(), (n or "").strip()) for o, n in pairs]
    news = {n for o, n in pairs if o and n}
    out = {}
    for o, n in pairs:
        if o and n and len(o) >= 2 and o not in out and not any(o in x for x in news):
            out[o] = n
    return sorted(out.items(), key=lambda kv: -len(kv[0]))


def _segments(sections):
    """원문 유지 장의 글 조각 (장, 줄, 칸 또는 -1, 글)"""
    for si, s in enumerate(sections):
        if s.get("kind") != "keep":
            continue
        for li, line in enumerate((s.get("body") or "").split("\n")):
            t = layout.decode(line)
            if t is None:
                yield si, li, -1, line
            else:
                for ci, c in enumerate(t["cells"]):
                    yield si, li, ci, c.get("t") or ""


def _one_line(text: str) -> str:
    """보여 줄 앞뒤 글: 줄바꿈·연속 공백을 한 칸으로 (바꿀 이름과 붙은 공백은 남김)"""
    return re.sub(r"\s+", " ", text)


def name_spots(sections: list[dict], pairs: list[tuple[str, str]], skips=()) -> list[dict]:
    """원문 유지 장에서 옛 값이 나온 곳을 문서 순서대로 (건너뛴 곳 제외).
    [{key, title, table, old, new, before, after}]. 겹치면 긴 옛 값 하나만"""
    skip = {tuple(k) for k in skips or [] if isinstance(k, list)}
    keep = {k for k in skips or [] if isinstance(k, str)}
    pairs = [(o, n) for o, n in pairs if o not in keep]
    out = []
    for si, li, ci, text in _segments(sections):
        taken, hits = [], []
        for old, new in pairs:
            at = text.find(old)
            while at >= 0:
                end = at + len(old)
                if not any(a < end and at < b for a, b in taken):
                    taken.append((at, end))
                    hits.append((at, old, new))
                at = text.find(old, end)
        for at, old, new in sorted(hits):
            key = [si, li, ci, at, old]
            if tuple(key) in skip:
                continue
            out.append({"key": key, "title": sections[si].get("title", ""), "table": ci >= 0, "old": old, "new": new,
                        "before": _one_line(text[max(0, at - 60):at]),
                        "after": _one_line(text[at + len(old):at + len(old) + 60])})
    return out


def replace_spot(sections: list[dict], key, new: str) -> bool:
    """key 자리의 옛 값을 new 로 (sections 를 고침). 그 자리 글이 이미 바뀌었으면 False"""
    try:
        si, li, ci, at, old = key
        s = sections[si]
        lines = (s.get("body") or "").split("\n")
        line = lines[li]
    except (ValueError, TypeError, IndexError):
        return False
    if s.get("kind") != "keep" or not isinstance(at, int) or at < 0 or not old:
        return False
    t = layout.decode(line) if ci >= 0 else None
    if ci >= 0 and (t is None or not 0 <= ci < len(t["cells"])):
        return False
    if t is not None:   # 표 칸: 칸 안의 표·부분 모양도 같이 맞춤
        if not layout.splice_cell(t["cells"][ci], at, old, new):
            return False
        lines[li] = layout.encode_table(t)
    else:
        if line[at:at + len(old)] != old:
            return False
        lines[li] = line[:at] + new + line[at + len(old):]
    s["body"] = "\n".join(lines)
    return True


def after_replace(skips: list, key, new: str, pairs) -> list:
    """key 자리를 new 로 바꾼 뒤의 건너뛸 곳: 같은 글 조각에서 그 뒤에 있는 건너뛴 곳의 글자 위치를 맞추고,
    새 값 안에 옛 값이 들어 있으면 ('옛공사' → '옛공사 본사') 그 자리를 건너뛰게 함 (같은 곳이 또 걸리지 않게)"""
    si, li, ci, at, old = key
    delta = len(new) - len(old)
    out = [k if isinstance(k, str) else
           [k[0], k[1], k[2], k[3] + delta if tuple(k[:3]) == (si, li, ci) and k[3] > at else k[3], k[4]] for k in skips]
    for o, _ in pairs:
        j = new.find(o)
        while j >= 0:
            out.append([si, li, ci, at + j, o])
            j = new.find(o, j + 1)
    return out


_TITLE_LINE = re.compile(r"사\s*업\s*명\s*[:：]\s*([^│\n]{3,100})")


def old_title(text: str) -> str:
    """제안요청서 글에서 '사 업 명 : …' 줄의 사업명 (공고명은 '[경쟁입찰]'·'2027년' 같은 말이 붙어 원문과 다를 때가 많음)"""
    m = _TITLE_LINE.search("\n".join(layout.flat(x) for x in (text or "").splitlines()[:400]))
    return re.sub(r"\s+", " ", m.group(1)).strip(" .") if m else ""


def other_orgs(sections: list[dict], orgs: list[str], ours: str = "") -> dict[str, int]:
    """원문 유지 장에 남은 다른 기관 이름과 횟수 (orgs: drafting._org_names(), 긴 이름부터)"""
    found = {}
    for s in sections:
        if s.get("kind") != "keep":
            continue
        body = "\n".join(layout.flat(x) for x in (s.get("body") or "").splitlines())
        for name in orgs:
            if name != ours and name in body:
                found[name] = found.get(name, 0) + body.count(name)
                body = body.replace(name, "")   # '한국철도공사'를 센 뒤 '철도공사'로 또 세지 않게
    return found


def standard(biz_type: str = "") -> list[dict]:
    return [{"title": t, "kind": k, "body": b} for t, k, b in _standard_chapters(template_kind(biz_type))]


def fill(text: str, draft) -> str:
    """공통 양식의 자리표시를 초안 값으로. 값이 없으면 '[작성 필요: …]'"""
    meta = draft.meta or {}
    values = {"{발주기관}": meta.get("org"), "{사업명}": draft.title, "{사업기간}": meta.get("period"),
              "{사업예산}": meta.get("budget"), "{계약방식}": meta.get("contract_method"),
              "{담당부서}": meta.get("manager_dept"), "{담당자}": meta.get("manager_name"),
              "{연락처}": meta.get("manager_contact")}
    def one(t: str) -> str:
        for key, value in values.items():
            t = t.replace(key, value or f"[작성 필요: {key[1:-1]}]")
        return t
    return "\n".join(layout.map_text(x, one) for x in (text or "").split("\n"))


def sections_of(draft) -> list[dict]:
    """초안의 장 목록 (마법사 없이 만든 초안은 표준 양식)"""
    return draft.sections or standard(draft.biz_type)


def overview_parts(draft) -> tuple[list[tuple[str, str]], list[tuple[str, str, str]]]:
    """사업 개요: ([(이름, 값)] 기본 항목, [(제목, 입력한 글, 비었을 때 작성방법)] 절). 입력한 글은 고치지 않고 그대로"""
    meta = {**(draft.meta or {}), "title": draft.title}
    basic = [(label, meta.get(k, "")) for k, label in BASIC]
    parts = [(title, (meta.get(k) or "").strip(), guide) for k, title, guide in OVERVIEW_PARTS]
    return basic, parts


def roman(i: int) -> str:
    return ROMAN[i] if i < len(ROMAN) else str(i + 1)
