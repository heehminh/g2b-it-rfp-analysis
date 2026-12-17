"""뉴스 기사에서 업계 동향 용어 뽑기 + 제안요청서에서 찾기

뽑는 후보: ① 영문 약어(RAG, MCP, LLM …)  ② '○○ AI' 꼴(피지컬 AI, 온디바이스 AI …)
③ 기술 말꼬리가 붙은 한글 낱말(○○에이전트, ○○플랫폼 …)  ④ 제목의 따옴표 속 이름('모두의 AI', '피클', '뮤즈' …).
기사 MIN_ARTICLES 건 이상에 나온 것만 용어로 올리고, 잡음은 관리자 화면에서 '제외'로 바꿉니다.
관리 화면에서 용어를 직접 더할 수도 있습니다 (자동으로 안 잡히는 서비스 이름 등).
"""
import re
from collections import defaultdict

from django.db import transaction

from . import glossary

MIN_ARTICLES = 5      # 최근 30일 저장 기사(하루 수백 건) 중 이 수 이상에 나온 말만 용어로 (기사를 쌓기 전에는 3)
# 너무 일반적이거나 회사·직함이라 용어가 아닌 것 (대소문자 무시, 공백 제거 비교)
STOP = {w.lower() for w in """
AI IT SW CEO CTO CIO CISO CFO COO KT SK LG KB NH IBM AWS MS USA US UK EU UN OECD GDP IPO M&A R&D PR HR
MOU AUD CES IDC IP OS CI CPI KRW USD ICT KOSPI KOSDAQ ETF NFT APP API OK TV PC 오픈AI 챗GPT SNS KAIST ETRI NIA KISA NIPA KIAT TTA 과기정통부 AI·SW
SKT KTX SRT CJ HD HL NC GS LS LX HMM KAI NHN SDS LIG KCC SPC CU KB국민 TIGER KODEX TGA B2B B2C B2G ESG MWC IFA GTC CEO CFO
LF BC ET FIRST VC PE IR AR VR XR UX UI HW Q1 Q2 Q3 Q4 1Q 2Q 3Q 4Q YoY QoQ BEP PER PBR ROE EPS GDP CPI PPI FOMC FED ECB IMF WTO
MBC KBS SBS JTBC YTN EBS MBN OBS TBS BNK DGB JB IBK KDB HP HPE AMD TSMC ASML LGU LGU+ UAE G7 G20 APEC NATO IITP KDI KISDI
TOP GA IQ DQ GEN SI DEX SGA RAN CNN BBC NYT WSJ FT AP KBO NBA NFL
""".split()}
# 뜻(설명)을 모르는 짧은 영문 약어(2~3자)는 대개 회사·방송사·기관 이름이라 화면에서 숨긴다 (is_noise_term).
# 진짜 기술 약어면 기본 설명(termdefs)이나 관리 화면 설명을 적거나 '승인'하면 보인다
RE_SHORT_ABBR = re.compile(r"[A-Za-z]{2,3}\+?")
RE_ENG = re.compile(r"(?<![A-Za-z0-9])([A-Z][A-Z0-9]{1,7}|[A-Z][a-z]+[A-Z][A-Za-z]*|[A-Za-z]+[0-9]+[A-Za-z]*)(?![A-Za-z0-9])")
RE_AI = re.compile(r"(?<![가-힣A-Za-z])([가-힣]{2,8})\s?AI(?![A-Za-z])")
SUFFIX = ("에이전트", "플랫폼", "컴퓨팅", "트윈", "자율주행", "반도체", "클라우드", "로봇", "양자", "블록체인",
          "메타버스", "제로트러스트", "마이데이터", "오픈소스", "모델", "챗봇", "칩")
RE_KO = re.compile(r"(?<![가-힣])([가-힣]{0,6}(?:%s))(?![가-힣])" % "|".join(SUFFIX))
# '○○ AI' 에서 ○○ 가 용어가 아니라 수식어·조사 붙은 말인 경우
RE_JOSA = re.compile(r"(?:는|은|인|한|의|을|를|에|도|로|과|와|서|이|가)$")
KO_AI_STOP = {"글로벌", "국내", "한국", "규모", "대규모", "소규모", "전체", "일반", "자체", "모든", "새로운", "다양한", "주요", "기업", "정부",
              "기반", "자사", "차세대", "최신", "지역주도형", "대한민국",   # 꾸밈말·정책 구호
              "통해", "언제까지", "올해", "최근", "세계", "특히", "넘어", "이제", "결국", "바로", "함께", "이번", "향후", "내년",
              "실제", "본격", "앞으로", "모두", "직접", "특화", "관련", "활용", "도입", "전문", "최초", "독자", "자체개발"}   # 문장 속 부사·흔한 말
# ④ 따옴표 속 이름: 서비스·정책 이름이 흔히 '…' 로 쓰인다. 말끝이 문장(…다, …요)이면 인용문이라 뺀다
RE_QUOTE = re.compile(r"[‘'\"“]([^‘’'\"“”\n…?!,·]{2,14})[’'\"”]")
QUOTE_STOP = {"맞손", "비상", "무료", "돌풍", "질주", "맞불", "출격", "승부수", "반격", "속도전", "격돌", "대전", "전쟁", "열풍", "독주",
              "빨간불", "파란불", "청신호", "적신호", "총력", "사활", "주목", "논란", "충격", "쇼크", "대박", "완판"}   # 기사 제목의 수사
QUOTE_END = re.compile(r"(?:다|요|까|죠|냐|네|자|라|고|며|면|게|지|해|임|함|음|중|것|수|등|때)$")
KO_STOP = set(SUFFIX) | {"플랫폼", "서비스플랫폼", "신모델", "새모델", "비즈니스모델"}  # 말꼬리만 있는 낱말은 용어가 아님


def _key(name: str) -> str:
    return re.sub(r"\s+", "", name).lower()


def extract(text: str) -> set:
    """기사 한 건에서 후보 용어 이름 집합 (같은 기사에서 여러 번 나와도 한 번)"""
    found = {}
    for m in RE_AI.finditer(text):
        if m.group(1) in KO_AI_STOP or RE_JOSA.search(m.group(1)):
            continue
        found.setdefault(_key(m.group(1) + "AI"), f"{m.group(1)} AI")
    for rx in (RE_ENG, RE_KO):
        for m in rx.finditer(text):
            w = m.group(1)
            found.setdefault(_key(w), w)
    for m in RE_QUOTE.finditer(text):
        w = re.sub(r"\s+", " ", m.group(1)).strip()
        if (len(_key(w)) >= 2 and w.count(" ") <= 2 and not QUOTE_END.search(w) and not w.isdigit() and w not in QUOTE_STOP
                and re.search(r"[가-힣A-Za-z]", w) and not re.search(r"\d+(?:만|억|조|명|건|일|년|월|%)", w)):
            found.setdefault(_key(w), w)
    return {v for k, v in found.items() if k not in STOP and v not in KO_STOP}


def is_noise(name: str) -> bool:
    """자동으로 뽑혔지만 용어가 아닌 꼴 ('통해 AI' 처럼 앞말이 부사·꾸밈말). 예전에 저장된 것도 화면에서 거르려고"""
    if _key(name) in STOP or name in QUOTE_STOP:
        return True
    m = re.fullmatch(r"([가-힣]+)\s?AI", name or "")
    return bool(m and (m.group(1) in KO_AI_STOP or RE_JOSA.search(m.group(1))))


def is_noise_term(h, known: set | None = None) -> bool:
    """화면(워드클라우드·이번 주 뜨는 용어·제안요청서 검색)에서 숨길 용어인가. '승인'한 용어는 늘 보임.
    ① 잡음 꼴(is_noise) ② 뜻을 모르는 짧은 영문 약어 (MBC·RAN 같은 회사·방송사 이름이 많음)
    known: 기본 IT 용어 사전(glossary)에 있는 이름의 _key 집합 (없으면 읽음)"""
    from .models import HotTerm
    from .termdefs import builtin
    if h.status == HotTerm.Status.APPROVED:
        return False
    if is_noise(h.name):
        return True
    if RE_SHORT_ABBR.fullmatch(h.name or "") and not (h.definition or "").strip() and not builtin(h.name):
        if known is None:
            known = {_key(t) for t, _a, _c in glossary.load_terms()}
        return _key(h.name) not in known
    return False


def exact_alias(name: str) -> str:
    """짧은 한글 이름(피클·뮤즈)은 다른 낱말 속에서 잡히지 않게 꺾쇠 별칭으로 (glossary.is_exact)"""
    return f"<{name}>" if re.fullmatch(r"[가-힣]{1,3}", name or "") else ""


def rank(items, min_articles: int = MIN_ARTICLES) -> list[tuple]:
    """기사 목록 → [(용어, 기사 수, 마지막 날짜)] 기사 수 많은 순.
    Google 뉴스에서 어떤 검색어로 모은 기사는 그 검색어 안에 든 용어의 수에는 넣지 않는다
    (검색어로 모았으니 당연히 나오는 것 — 세면 한 번 올라온 용어가 영영 떨어지지 않음)"""
    count, last, names = defaultdict(int), {}, {}
    for it in items:
        q = _key(it.get("query") or "")
        for w in extract(f"{it['title']} {it['desc']}"):
            k = _key(w)
            if q and k in q:
                continue
            count[k] += 1
            names.setdefault(k, w)
            if it.get("day") and it["day"] > last.get(k, it["day"].min):
                last[k] = it["day"]
    return sorted(((names[k], n, last.get(k)) for k, n in count.items() if n >= min_articles),
                  key=lambda r: (-r[1], r[0]))


@transaction.atomic
def save(rows) -> tuple[int, int]:
    """뽑은 용어를 DB에 반영. 이미 있는 용어는 기사 수·날짜만 갱신(상태·별칭은 그대로). 반환: (새 용어, 갱신)"""
    from .models import HotTerm
    have = {_key(t.name): t for t in HotTerm.objects.all()}
    new = upd = 0
    for name, n, day in rows:
        t = have.get(_key(name))
        if t:
            t.articles, t.last_seen = n, day or t.last_seen
            t.save(update_fields=["articles", "last_seen", "updated"])
            upd += 1
        else:
            HotTerm.objects.create(name=name, articles=n, last_seen=day, aliases=exact_alias(name))
            new += 1
    return new, upd


def active_terms() -> list[tuple]:
    """제외하지 않은 업계 동향 용어 → [(용어, [별칭들], 분류)]. 기본 사전에 있는 용어는 그 별칭도 함께 찾음"""
    from .models import HotTerm
    known = {_key(t): (a, c) for t, a, c in glossary.load_terms()}
    terms = []
    names = set(known)
    for h in HotTerm.objects.exclude(status=HotTerm.Status.IGNORED):
        if is_noise_term(h, names):
            continue
        al = [a.strip() for a in h.aliases.split("|") if a.strip()]
        al += known.get(_key(h.name), ([], ""))[0]
        if not any(glossary.is_exact(a) and _key(glossary.bare(a)) == _key(h.name) for a in al):
            al.append(h.name)          # <피클> 처럼 낱말로만 찾게 한 이름은 그냥 이름으로 다시 찾지 않음
        terms.append((h.name, list(dict.fromkeys(al)), "업계 동향 용어"))
    return terms


def compiled_active():
    return glossary.compile_terms(active_terms())


def find_in_rfps(terms=None, context: int = 40) -> list[dict]:
    """업계 동향 용어별로 나온 제안요청서·사업. 같은 내용 문서(duplicate_of)는 한 번만.
    terms: [(용어, [별칭], 분류)] (없으면 제외하지 않은 업계 동향 용어 전체)
    반환: [{term, projects: [{project, file, document_id, snippet}], n_projects}] 사업 수 많은 순"""
    from .models import Document
    terms = terms if terms is not None else active_terms()
    finders = [(t, glossary.Finder(al)) for t, al, _c in terms]
    hits = {t: {} for t, _f in finders}
    docs = Document.objects.filter(kind=Document.Kind.RFP, duplicate_of__isnull=True).exclude(text="") \
        .select_related("notice__project")
    for d in docs.iterator():
        proj = d.notice.project
        if not proj:
            continue
        low = d.text.lower()
        if len(low) != len(d.text):                        # 소문자로 바꿀 때 길이가 변하는 드문 글자가 있으면 위치가 어긋나므로 대신
            low = "".join(c if len(c.lower()) != 1 else c.lower() for c in d.text)
        for term, f in finders:
            if proj.id in hits[term]:
                continue
            m = f.search(low)
            if m:
                s = re.sub(r"\s+", " ", d.text[max(m[0] - context, 0):m[1] + context])
                hits[term][proj.id] = {"project": proj, "file": d.file_name, "document_id": d.id, "snippet": s}
    out = [{"term": t, "projects": list(h.values()), "n_projects": len(h)} for t, h in hits.items()]
    return sorted(out, key=lambda r: (-r["n_projects"], r["term"]))


def find_in_rfps_cached(timeout: int = 7 * 24 * 3600) -> list[dict]:
    """find_in_rfps 결과를 파일 캐시(persist)에 보관 (전체 제안요청서를 훑는 데 약 8초).
    서버를 다시 켜도 남고, 매일 자동 수집(collect_daily)이 끝날 때 미리 계산해 둔다.
    용어·별칭·상태를 바꾸거나 제안요청서가 늘고 바뀌면 키가 달라져서 자동으로 다시 계산"""
    import hashlib
    from django.core.cache import caches
    cache = caches["persist"]
    from django.db.models import Count, Max, Sum
    from .models import Document
    terms = active_terms()
    sig = Document.objects.filter(kind=Document.Kind.RFP, duplicate_of__isnull=True).exclude(text="") \
        .aggregate(n=Count("id"), last=Max("id"), size=Sum("size"), proj=Sum("notice__project_id"))
    key = "hotterms:rfps:" + hashlib.sha1(repr((terms, sorted(sig.items()))).encode()).hexdigest()
    res = cache.get(key)
    if res is None:
        res = find_in_rfps(terms)
        cache.set(key, res, timeout)
    return res
