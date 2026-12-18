"""리포트 1부 '제도·지침 변화' (작업지시서 T-12): 그 달 기사·유관기관 보고서에서 공공 IT 제도·지침·법령 소식만 골라 발표 단위로 묶음.

RFP 작성자에게 필요한 제도 지식(SW진흥법·과업심의·대가산정·공공 AI 가이드라인·개인정보 안전조치 기준 …)을 리포트에 보이려는 것.

1. 고르기 — 제목에 둘 다 있어야 함
   - 문서 낱말(DOC): 가이드라인·지침·안내서·고시·시행령·개정안·입법예고·대가산정·기준 마련 …
   - 공공 IT 제도 주체(ACTORS: 행안부·과기정통부·조달청·개인정보위·국정원·KISA·NIA …) 또는 공공 IT 낱말(PUBLIC: 공공·정부·전자정부·정보화·SW진흥법·조달)
   - 뺌: 해외 소식(美·일본·EU …), 블로그(브런치·note …), 칼럼·기고·사설
   - 유관기관 보고서는 발행 기관이 PUBLISHERS 에 있을 때만 (일본 경제산업성·자본시장연구원 같은 것은 제목만으로 걸림)
2. 묶기 — 같은 발표를 여러 언론이 쓰므로 한 줄 = 한 제도
   - 제목의 따옴표·「」 안 이름(문서 낱말이 든 것)이 같으면 한 묶음 (기호를 지워 'UI·UX' = 'UI/UX')
   - 아니면 같은 기관(또는 둘 다 기관 없음)이고 핵심 글자(기관 이름·문서 낱말·단계 말을 뺀 제목)의 글자 두 개씩이
     CORE_MIN 개 이상 또는 CORE_RATIO 이상 겹치는 묶음
3. 한 줄: 대표 제목·링크, 기관, 종류(법령·지침·제도), 단계(나옴 = 배포·마련·시행 → RFP 반영 검토 / 진행 중 = 입법예고·의결·추진 → 지켜볼 것), 기사 수, 첫·마지막 날
"""
import re
from collections import Counter
from datetime import date

DOC = re.compile(r"가이드라인|가이드북|지침|안내서|매뉴얼|(?<![가-힣])고시(?!스템|험|원)|시행령|시행규칙|개정안|법률안|입법\s?예고|대가\s?산정|표준\s?계약|"
                 r"기준\s?(?:마련|개정|제시|수립|시행|제정)|(?:법|규정|제도)\s?(?:개정|개선)|법\s?시행")
# (찾을 말, 보일 이름) — 앞에서부터 처음 맞는 것
ACTORS = [
    (r"행안부|행정안전부", "행정안전부"), (r"과기정통부|과학기술정보통신부|과기부", "과학기술정보통신부"),
    (r"조달청", "조달청"), (r"개인정보위|개보위|개인정보\s?보호위원회|개인정보\s?보호법|개보법", "개인정보보호위원회"),
    (r"국정원|국가정보원", "국가정보원"), (r"디지털플랫폼정부|디플정", "디지털플랫폼정부위원회"),
    (r"기재부|기획재정부|재경부|재정경제부", "기획재정부"), (r"KISA|인터넷진흥원", "한국인터넷진흥원"), (r"\bNIA\b|지능정보사회진흥원", "한국지능정보사회진흥원"),
    (r"SPRi|소프트웨어정책연구소", "소프트웨어정책연구소"), (r"\bTTA\b|정보통신기술협회", "한국정보통신기술협회"),
    (r"NIPA|정보통신산업진흥원", "정보통신산업진흥원"), (r"KOSA|소프트웨어산업협회", "한국소프트웨어산업협회"),
    (r"과방위|과학기술정보방송통신위원회", "국회 과방위"), (r"감사원", "감사원"),
]
_ACTORS = [(re.compile(p), name) for p, name in ACTORS]
PUBLIC = re.compile(r"공공|정부|전자정부|정보화|행정기관|SW\s?진흥법|소프트웨어\s?진흥법|조달|과업\s?심의")
FOREIGN = re.compile(r"美|미국|일본|日|EU|유럽|중국|中|英|영국|트럼프|백악관|독일|프랑스|호주|인도|뉴욕|캘리포니아|글로벌 AI 동향")
COLUMN = re.compile(r"^\s*[\[【<]\s*[^\]】>]*(?:칼럼|기고|사설|인터뷰|기자수첩|시론|논단|데스크|단상|활용법|오피니언|전문가)")
BLOG = re.compile(r"브런치|^note$|tistory|티스토리|블로그|velog|medium|네이버 포스트", re.I)
PUBLISHERS = ("과학기술정보통신부", "행정안전부", "조달청", "개인정보보호위원회", "국가정보원", "한국인터넷진흥원",
              "한국지능정보사회진흥원", "소프트웨어정책연구소", "한국정보통신기술협회", "정보통신산업진흥원", "정보통신기획평가원",
              "디지털플랫폼정부위원회")
LAW = re.compile(r"법|시행령|시행규칙|입법|(?<![가-힣])고시(?!스템|험|원)|개정안|법률안")
RULE_DOC = re.compile(r"가이드라인|가이드북|지침|안내서|매뉴얼|기준|표준\s?계약")
STRONG_RULE = re.compile(r"가이드라인|가이드북|지침|안내서|매뉴얼|표준\s?계약")   # '기준 마련'만으로는 지침인지 법령 설명인지 모름
# 같은 기관이 같은 법령 문서를 다루면 핵심 글자 하나만 겹쳐도 같은 발표 ('개보위, AI개발 특례 시행령' ~ 'AI 개인정보 활용 특례 …시행령 개정안'),
# 같은 지침류 문서(안내서·가이드라인 …)면 두 개 ('안전성 확보조치 기준 안내서 개정' ~ '안전조치 안내서 개정…취약점 점검')
LAW_DOC = re.compile(r"시행령|시행규칙|법률안|개정안|(?<![가-힣])고시(?!스템|험|원)")
PENDING = re.compile(r"입법\s?예고|의결|추진|검토|예정|연내|연말|만지작|문턱|논의|발의|착수|앞두|준비|필요|해야|촉구|건의")
DONE = re.compile(r"배포|마련|공개|발표|시행|제정|확정|발간|개정(?!안)|내놨|나왔|선보|도입")
_QUOTE = re.compile(r"[‘'“\"「『<《]([^’'”\"」』>》]{3,60})[’'”\"」』>》]")
# 같은 기관이면 '핵심 글자'(기관 이름·문서 낱말·단계 말을 뺀 제목)의 글자 두 개씩이 CORE_MIN 개 이상 또는 CORE_RATIO 이상 겹칠 때 같은 발표
# ('KOSA, AI 사업 대가산정 로드맵 공개' ~ 'KOSA, AI 사업 대가산정 기준 손본다', '개보위, AI개발 특례 시행령' ~ 'AI 개인정보 활용 특례 …시행령')
_CORE_STOP = re.compile("|".join(p for p, _n in ACTORS) + r"|가이드라인|가이드북|지침|안내서|매뉴얼|기준|시행령|시행규칙|개정안|개정|"
                        r"입법예고|입법|예고|마련|배포|공개|발표|발간|추진|제시|시행|정부|공공|논의|연내|연말|속도|확정|위해|대비|강화|"
                        r"선제|대응|위한|관련|종합|이렇게|개인정보|정보보호|AI|인공지능", re.I)   # 개인정보위 기사마다 나오는 말은 주제가 아님
CORE_MIN = 4
CORE_RATIO = 0.3
TOP = 30            # 저장하는 줄 수 (화면은 SHOW 개, 나머지는 접음)
SHOW = 12


def _norm(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣]", "", text or "").lower()


def actor(text: str) -> str:
    for pat, name in _ACTORS:
        if pat.search(text):
            return name
    return ""


def is_policy(title: str, press: str = "") -> bool:
    """제도·지침 기사인가 (제목·언론사만 봄)"""
    t = title or ""
    if not DOC.search(t) or FOREIGN.search(t) or COLUMN.search(t) or BLOG.search(press or ""):
        return False
    return bool(actor(t) or actor(press or "") or PUBLIC.search(t))   # 부처 보도자료 피드는 언론사 = 부처 이름(과기정통부·행정안전부 …)


def kind(text: str) -> str:
    """법령 / 지침 / 제도. 가이드라인·안내서 같은 말이 있으면 지침, 법·시행령이면 법령, '기준'만 있으면 제도(어느 쪽과도 묶일 수 있음)"""
    if STRONG_RULE.search(text):
        return "지침"
    if LAW.search(text):
        return "법령"
    return "지침" if RULE_DOC.search(text) and not re.search(r"기준\s?(?:마련|제시|만든)", text) else "제도"


def stage(text: str) -> str:
    """나옴(이미 나온 것 → RFP 반영 검토) / 진행 중(입법예고·의결·추진 → 지켜볼 것)"""
    return "진행 중" if PENDING.search(text) else "나옴" if DONE.search(text) else "진행 중"


def _core(title: str) -> set:
    s = _norm(_CORE_STOP.sub(" ", title))
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _same_topic(a: set, b: set, strict: bool = False) -> bool:
    common = len(a & b)
    many, most = common >= CORE_MIN, bool(common) and common / (min(len(a), len(b)) or 1) >= CORE_RATIO
    return (many and most) if strict else (many or most)


def _score(a: dict, b: dict, similarity) -> float:
    """두 기사가 같은 발표인 정도 (0 = 다름, 클수록 확실). 이을 때 큰 것부터 이음"""
    if a["key"] and b["key"] and (a["key"] == b["key"] or similarity(a["key"], b["key"]) >= 0.8):
        return 2.0
    if not _same(a, b, similarity):
        return 0.0
    common = len(a["core"] & b["core"])
    return max(common / (min(len(a["core"]), len(b["core"])) or 1), 0.01)


def _same(a: dict, b: dict, similarity) -> bool:
    """두 기사가 같은 발표인가.
    - 문서 이름(따옴표 안)이 같으면 같음
    - 아니면 핵심 글자가 겹쳐야 함(_same_topic). 전체 제목끼리는 비교하지 않음: 긴 제목이 '개인정보위·개정·시행' 같은 글자를
      많이 품어 짧은 제목이 포함된 것처럼 나옴
    - 법령(시행령)과 지침(안내서)은 안 섞음 ('제도'는 어느 쪽과도)
    - 기관이 같으면(둘 다 없음 포함) 보통 기준, 한쪽만 기관이 나왔으면('정부, …' ~ '과기정통부, …') 더 엄격히, 기관이 다르면 안 묶음"""
    if a["key"] and b["key"] and (a["key"] == b["key"] or similarity(a["key"], b["key"]) >= 0.8):
        return True
    if a["kind"] != b["kind"] and "제도" not in (a["kind"], b["kind"]):
        return False
    if a["who"] and b["who"] and a["who"] != b["who"]:
        return False
    if a["who"] and a["who"] == b["who"]:
        common = len(a["core"] & b["core"])
        if (a["laws"] & b["laws"] and common) or (a["rules"] & b["rules"] and common >= 2):   # 같은 기관의 같은 문서 종류
            return True
    return _same_topic(a["core"], b["core"], strict=bool(a["who"]) != bool(b["who"]))


def _key(title: str) -> str:
    """제목의 따옴표 안 이름 중 문서 낱말이 든 것 (정규화). 없으면 ''"""
    for m in _QUOTE.finditer(title):
        if DOC.search(m.group(1)) or RULE_DOC.search(m.group(1)):
            return _norm(m.group(1))
    return ""


def group(items: list[dict]) -> list[dict]:
    """[{title, link, press, day, src, publisher?}] → 발표 단위 묶음 (기사 수 많은 순)"""
    from .gaps import similarity
    rows = []
    for it in sorted(items, key=lambda x: (x["day"], x["title"])):
        title = (it["title"] or "").strip()
        rows.append({"it": {**it, "title": title}, "key": _key(title), "core": _core(title), "kind": kind(title),
                     "who": actor(title) or it.get("publisher", ""), "laws": {_norm(m) for m in LAW_DOC.findall(title)},
                     "rules": {_norm(m) for m in STRONG_RULE.findall(title)}})
    # 기사 두 개씩 비교해 같은 발표면 이음 (union-find). 한 묶음에만 붙여 보면 처리 순서에 따라 같은 발표가 둘로 갈림.
    # 확실한 쌍부터 잇고, 법령 묶음과 지침 묶음은 '제도' 기사(예: '…안전조치·위험평가 기준 마련')를 다리로 해서 합쳐지지 않게 함
    parent = list(range(len(rows)))
    kinds = [{r["kind"]} - {"제도"} for r in rows]

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    edges = sorted(((sc, i, j) for i, a in enumerate(rows) for j in range(i)
                    if (sc := _score(a, rows[j], similarity))), key=lambda e: (-e[0], e[1], e[2]))
    for _sc, i, j in edges:
        ri, rj = root(i), root(j)
        if ri == rj or len(kinds[ri] | kinds[rj]) > 1:
            continue
        parent[ri] = rj
        kinds[rj] |= kinds[ri]
    groups = {}
    for i, r in enumerate(rows):
        groups.setdefault(root(i), {"items": []})["items"].append(r["it"])
    groups = list(groups.values())
    out = []
    for g in groups:
        xs = g["items"]
        text = " ".join(x["title"] for x in xs)
        stages = Counter(stage(x["title"]) for x in xs)
        who = Counter(a for a in (actor(x["title"]) or x.get("publisher", "") for x in xs) if a)
        # 대표: 문서 이름(따옴표)이 있고 주체가 나온 제목 → 짧은 것
        rep = min(xs, key=lambda x: (not _key(x["title"]), not actor(x["title"]), len(x["title"])))
        out.append({"title": rep["title"], "link": rep["link"], "press": rep.get("press", ""), "src": rep["src"],
                    "issuer": who.most_common(1)[0][0] if who else "", "kind": kind(text),
                    "stage": "나옴" if stages["나옴"] > stages["진행 중"] else "진행 중",
                    "n": len(xs), "first": min(x["day"] for x in xs).isoformat(), "last": max(x["day"] for x in xs).isoformat(),
                    "more": [{"title": x["title"], "link": x["link"], "press": x.get("press", "")}
                             for x in sorted(xs, key=lambda x: x["day"], reverse=True) if x is not rep][:4],
                    "links": [x["link"] for x in xs]})             # 관리자가 '제외'하면 묶음 기사 모두를 뺌
    out.sort(key=lambda g: g["last"], reverse=True)          # 같은 기사 수면 최근 것 먼저
    out.sort(key=lambda g: -g["n"])
    return out


def month(month_d: date) -> dict:
    """그 달(month_d 가 든 달)의 제도·지침 변화 → Report.data["policy"]"""
    from .models import NewsArticle, OrgReport, PolicyIgnore
    from .report import add_months
    start = month_d.replace(day=1)
    end = add_months(start, 1)
    ignored = set(PolicyIgnore.objects.values_list("link", flat=True))   # 관리자가 잡음으로 '제외'한 묶음의 기사
    items = []
    for a in NewsArticle.objects.filter(day__gte=start, day__lt=end).only("title", "link", "press", "day", "source"):
        if a.link not in ignored and is_policy(a.title, a.press):
            items.append({"title": a.title, "link": a.link, "press": a.press or a.source, "day": a.day, "src": "news",
                          **({"publisher": who} if (who := actor(a.press or "")) else {})})
    n_reports = 0
    for r in OrgReport.objects.filter(day__gte=start, day__lt=end).only("title", "link", "publisher", "day"):
        if (r.link not in ignored and any(p in (r.publisher or "") for p in PUBLISHERS) and DOC.search(r.title)
                and not FOREIGN.search(r.title)):
            n_reports += 1
            pub = next(p for p in PUBLISHERS if p in r.publisher)
            items.append({"title": r.title, "link": r.link, "press": pub, "publisher": pub, "day": r.day, "src": "report"})
    groups = group(items)
    return {"as_of": date.today().isoformat(),                 # 따로 다시 계산(--policy-only·'제외')하면 리포트 기준일보다 뒤일 수 있음
            "items": groups[:TOP], "total": len(groups), "articles": len(items) - n_reports, "reports": n_reports,
            "show": SHOW, "hidden": max(0, min(len(groups), TOP) - SHOW)}
