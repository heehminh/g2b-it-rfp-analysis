"""IT 용어 사전 + 동향 키워드 집계.

공개 사전에는 RAG, 피지컬 AI 같은 새 용어가 늦게 올라오므로 사전을 직접 관리합니다.
- 기본 용어는 아래 BUILTIN. 용어를 더하거나 별칭을 고치려면 `99_참고자료/IT용어사전.csv` 에
  `용어,별칭(|로 구분),분류` 줄을 적습니다 (같은 용어 이름이면 파일 쪽이 우선).
- 집계는 공고가 아니라 사업 단위: 한 사업에서 용어가 몇 번 나와도 1건으로 셉니다.
  글을 훑는 범위는 사업명·공고명·요구사항 명칭·정의·세부내용.
"""
import csv
import re
from collections import Counter, defaultdict
from pathlib import Path

# (용어, [별칭], 분류). 영문 별칭은 대소문자 무시, 앞뒤에 영문자가 붙으면 다른 말로 봅니다 (RAG ≠ storage)
BUILTIN = [
    ("생성형 AI", ["생성형 AI", "생성형AI", "생성AI", "Generative AI", "GenAI", "LLM", "대규모 언어모델", "초거대 AI"], "AI"),
    ("RAG", ["RAG", "검색증강생성", "검색 증강 생성"], "AI"),
    ("피지컬 AI", ["피지컬 AI", "피지컬AI", "Physical AI"], "AI"),
    ("AI 에이전트", ["AI 에이전트", "에이전트 AI", "AI Agent", "Agentic AI", "에이전틱"], "AI"),
    ("챗봇", ["챗봇", "Chatbot", "대화형 AI"], "AI"),
    ("인공지능", ["인공지능", "AI", "머신러닝", "기계학습", "딥러닝"], "AI"),
    ("RPA", ["RPA", "로봇 프로세스 자동화"], "자동화"),
    ("디지털 트윈", ["디지털 트윈", "디지털트윈", "Digital Twin"], "융합"),
    ("빅데이터", ["빅데이터", "Big Data"], "데이터"),
    ("데이터 플랫폼", ["데이터 플랫폼", "데이터플랫폼", "데이터 레이크", "데이터 웨어하우스"], "데이터"),
    ("클라우드", ["클라우드", "Cloud", "SaaS", "PaaS", "IaaS"], "인프라"),
    ("제로트러스트", ["제로트러스트", "제로 트러스트", "Zero Trust"], "보안"),
    ("양자", ["양자암호", "양자내성", "PQC", "양자컴퓨팅"], "보안"),
    ("블록체인", ["블록체인", "Blockchain"], "융합"),
    ("메타버스", ["메타버스", "Metaverse"], "융합"),
    ("마이데이터", ["마이데이터", "MyData"], "데이터"),
    ("로우코드", ["로우코드", "로코드", "Low-code", "Low code", "노코드"], "개발"),
    ("MSA", ["MSA", "마이크로서비스"], "개발"),
    ("DevSecOps", ["DevSecOps", "DevOps"], "개발"),
    ("ERP", ["ERP", "전사적 자원 관리", "전사적자원관리"], "업무시스템"),
]
CSV_PATH = Path("99_참고자료") / "IT용어사전.csv"


def load_terms(base_dir=None):
    """BUILTIN + 사용자 CSV → [(용어, [별칭], 분류)]"""
    terms = {t: (list(a), c) for t, a, c in BUILTIN}
    from django.conf import settings
    from .keepcopy import guard
    path = Path(base_dir or settings.BASE_DIR) / CSV_PATH
    if guard(path):   # 사본(IT용어사전.csv.bak)과 맞춤, 지워졌으면 되살림
        with open(path, encoding="utf-8-sig", newline="") as f:
            for row in csv.reader(f):
                if not row or not row[0].strip() or row[0].lstrip().startswith("#"):
                    continue
                name = row[0].strip()
                aliases = [a.strip() for a in (row[1] if len(row) > 1 else "").split("|") if a.strip()] or [name]
                terms[name] = (aliases, row[2].strip() if len(row) > 2 else "")
    return [(t, a, c) for t, (a, c) in terms.items()]


# <피클> 처럼 꺾쇠로 감싼 한글 별칭은 '낱말'로만 찾는다: 앞에 한글이 붙으면 안 되고(해피클릭 ✗),
# 뒤에는 조사만 붙을 수 있다(피클은 ✓, 뮤즈온 ✗). 짧은 서비스 이름이 다른 낱말 속에서 잡히지 않게.
JOSA_AFTER = "(?:으로|에서|에게|까지|부터|처럼|보다|이나|이며|이다|은|는|이|가|을|를|의|에|와|과|로|도|만|나|랑)"


def is_exact(alias: str) -> bool:
    return len(alias) > 2 and alias[0] == "<" and alias[-1] == ">"


def bare(alias: str) -> str:
    """별칭에서 꺾쇠 표시를 뗀 글 (검색어·표시용)"""
    return alias[1:-1].strip() if is_exact(alias) else alias


def _alias_regex(alias: str) -> str:
    # 공백은 있든 없든 맞게, 영문 별칭은 앞뒤가 영문자가 아닐 때만
    exact = is_exact(alias)
    alias = bare(alias)
    body = r"\s*".join(re.escape(p) for p in alias.split())
    if exact:
        return r"(?<![가-힣A-Za-z0-9])" + body + rf"(?={JOSA_AFTER}?(?![가-힣A-Za-z0-9]))"
    return (r"(?<![A-Za-z])" if alias[0].isascii() and alias[0].isalpha() else "") + body + \
           (r"(?![A-Za-z])" if alias[-1].isascii() and alias[-1].isalpha() else "")


class Finder:
    """한 용어(별칭 여러 개)를 큰 글에서 빨리 찾기. 결과는 compile_terms 의 정규식 .search 와 같음.

    '(?<![A-Za-z])SDV' 처럼 앞을 보는 조건으로 시작하거나 re.I 가 붙은 정규식은 파이썬이 빠른 문자열 찾기를
    못 쓰고 글자마다 맞춰 봐서, 제안요청서 전체(8천만 자)를 용어 하나에 1~4초씩 걸려 훑는다.
    그래서 소문자로 바꾼 글에서 별칭의 첫 조각을 str.find 로 찾고(C 속도), 그 자리에서만 정규식을 맞춰 본다."""

    def __init__(self, aliases):
        order = sorted((a for a in aliases if a.strip()), key=len, reverse=True)   # compile_terms 와 같은 순서
        self.parts = [(bare(a).split()[0].lower(), re.compile(_alias_regex(a.lower()))) for a in order]

    def search(self, low: str):
        """low: 소문자로 바꾼 글. 가장 앞에서 맞는 (시작, 끝). 같은 자리면 긴 별칭 우선. 없으면 None"""
        best = None
        for k, (head, rx) in enumerate(self.parts):
            i = low.find(head)
            while i != -1 and (best is None or i <= best[0]):
                m = rx.match(low, i)
                if m:
                    if best is None or (i, k) < (best[0], best[2]):
                        best = (i, m.end(), k)
                    break
                i = low.find(head, i + 1)
        return best[:2] if best else None


def compile_terms(terms):
    return [(t, c, re.compile("|".join(_alias_regex(a) for a in sorted(al, key=len, reverse=True)), re.I))
            for t, al, c in terms]


def find_terms(text: str, compiled) -> set:
    return {t for t, _c, rx in compiled if rx.search(text or "")}


def project_texts():
    """사업 id → (최초 확인일, 훑을 글 전체)"""
    from .models import Project, Requirement
    out = {}
    for p in Project.objects.prefetch_related("notices"):
        out[p.id] = [p.first_seen, [p.name] + [n.title for n in p.notices.all()]]
    for pid, n, d, det in Requirement.objects.values_list("project_id", "name", "definition", "detail").iterator():
        if pid in out:
            out[pid][1].extend((n, d, det))
    return {pid: (day, "\n".join(x for x in parts if x)) for pid, (day, parts) in out.items()}


def keyword_trend(base_dir=None, by="month"):
    """용어별 사업 수와 기간별(월/연) 사업 수. 반환: [(용어, 분류, 전체, {기간: 수})] 많은 순"""
    compiled = compile_terms(load_terms(base_dir))
    total, per, cat = Counter(), defaultdict(Counter), {t: c for t, c, _ in compiled}
    for day, text in project_texts().values():
        period = (day.strftime("%Y-%m" if by == "month" else "%Y") if day else "미상")
        for t in find_terms(text, compiled):
            total[t] += 1
            per[t][period] += 1
    return [(t, cat[t], n, dict(per[t])) for t, n in total.most_common()]
