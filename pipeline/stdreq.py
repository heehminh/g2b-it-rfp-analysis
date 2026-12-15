"""표준 요구사항 사전: 여러 제안요청서에 나오는 같은 요구사항(gaps 의 명칭 묶음)의 세부내용을 항목 단위로 모아,
많은 사업에 공통으로 나오는 항목만 남긴 '바로 쓸 수 있는 요구사항'을 만든다. 특정 제안요청서 한 건에서 가져오지 않는다.

1. 세부내용 → 항목 (split_items): 글머리(·○◦□■ ㅇ 1) 가) 와 하위 글머리(- ∘ ▪ •)에서 나누고, 표 찌꺼기('│ 산출 정보 …')를 자름
2. 묶음 안 모든 요구사항의 항목을 명칭 묶기와 같은 방법(gaps.cluster_rows, 글자 두 개씩 겹침)으로 묶고 기관 수를 셈
   (사업이 아니라 기관: 같은 기관이 해마다 낸 비슷한 제안요청서를 여러 번 세지 않게). 한두 곳에만 있는 찌꺼기·기관 고유 문장은
   여기서 걸러짐
3. 세부내용이 있는 기관 중 COMMON_SHARE 이상 → 공통 항목, OPTION_SHARE 이상(두 곳 이상) → 선택 항목
4. 대표 문장: 가장 많이 쓴 표현. 다른 기관 이름이 든 표현은 쓰지 않고, 사업마다 숫자가 다르면 숫자를 '[수치]'로
5. 차례: 항목이 세부내용 안에서 나오는 상대 위치의 평균
AI 를 쓰지 않으므로 모든 항목에 '몇 곳에서 나왔는지' 근거가 남는다.

쓰는 곳: 마법사 초안(공통 항목), 요구사항 편집 화면의 체크 목록(공통·선택), 동향 요구사항(THEMES, 아래)
- representative: 사전이 없는 요구사항을 한 건에서 가져올 때 어느 것에서 가져올지 (마법사)
- Index: 분야의 사전에서 명칭이 가장 비슷한 것 찾기 (쓰지 않음 hidden 은 빼고, 검토 완료를 먼저)
- 반기별 비율(series)·늘어나는지(rising): 사업의 처음 확인일(first_seen) 반기마다, 그 요구사항이 있는 사업 / 그 반기 사업
- 동향 요구사항(build_themes): 주제(생성형 AI 등) 말이 이름에 든 요구사항을 분야 가리지 않고 모아 하나로. 새 기능이라 기관마다
  쓰는 말이 달라 '공통'은 거의 없으므로, 두 기관 이상에 나온 항목을 모두 '선택'으로 둠
"""
import re
from collections import Counter, defaultdict
from statistics import mean

from . import gaps, glossary
from .models import Project, Requirement, StdRequirement
from .store import normalize_org

COMMON_SHARE = 0.5    # 세부내용이 있는 사업 중 이 비율 이상에 나오면 공통 항목
OPTION_SHARE = 0.2    # 이 비율 이상(그리고 두 곳 이상)이면 선택 항목
MIN_ORGS = 3          # 세부내용이 있는 기관이 이보다 적은 묶음은 사전에 넣지 않음
MAX_ITEMS = 25        # 항목 수 상한 (공통 먼저)
NUM_SLOT = "[수치]"

# 줄 안의 글머리: 앞이 줄 처음이거나 빈칸일 때만 (낱말 안의 '-'·'·' 는 그대로)
_TOP = r"[·○◦□■❍￮◯●①-⑳\uf06d\uf06e\uf0a7\uf0fc\uf09f\uf0d8]|ㅇ(?=\s)|\d{1,2}\)(?=\s)|[가-하]\)(?=\s)|\(\d{1,2}\)(?=\s)"
_SUB = r"-(?=\s)|[∘▪•]|ㄴ(?=\s)"
_MARK = re.compile(rf"(?:^|(?<=\s))(?:({_TOP})|({_SUB}))\s*")
_TABLE = re.compile(r"\s*│.*$", re.S)        # 표로 읽힌 세부내용 끝의 '│ 산출 정보 │ …'
# 수치 칸으로 바꿀 숫자: 글자·'-' 에 붙은 숫자(SHA-256, ISO27001)와 조항·차례(제3자, 제16조, 1단계 아닌 '제N○')는 빼고
_NUM = re.compile(r"(?<![A-Za-z\-제\d.,])\d[\d,.]*(?![A-Za-z\-]|\d|[조항호장자차])")


def split_items(detail: str) -> list[tuple[str, int]]:
    """세부내용 → [(항목 글, 단계)], 단계 0 = 항목, 1 = 하위 항목. 너무 짧은 조각(글자 4개 미만)은 버림"""
    out = []
    for line in (detail or "").splitlines():
        line = _TABLE.sub("", line).strip()
        if not line:
            continue
        level = 0
        marks = list(_MARK.finditer(line))
        if not marks or marks[0].start() > 0:
            marks = [None] + marks
        for i, m in enumerate(marks):
            start = m.end() if m else 0
            end = marks[i + 1].start() if i + 1 < len(marks) else len(line)
            if m:
                level = 1 if m.group(2) else 0
            text = re.sub(r"\s+", " ", line[start:end]).strip(" ,.;")
            if len(gaps.normalize(text)) >= 4:
                out.append((text[:300], level))
    return out


def _org_pattern(org_names):
    names = [n for n in org_names or [] if len(n) >= 3]
    return re.compile("|".join(map(re.escape, names))) if names else None


def _rep(surfaces: Counter, orgs) -> str | None:
    """대표 문장: 가장 많이 쓴 표현(같으면 긴 것). 기관 이름이 든 표현은 빼고,
    숫자 중 다른 표현에는 없는 것(사업마다 다른 수치)은 '[수치]'"""
    clean = [(n, s) for s, n in surfaces.items() if not (orgs and orgs.search(s))]
    if not clean:
        return None
    rep = max(clean, key=lambda x: (x[0], len(x[1])))[1]
    if len(surfaces) > 1:
        sets = [set(_NUM.findall(s)) for s in surfaces]
        rep = _NUM.sub(lambda m: m.group(0) if all(m.group(0) in x for x in sets) else NUM_SLOT, rep)
        rep = re.sub(re.escape(NUM_SLOT) + r"(?:\s*[~\-]\s*" + re.escape(NUM_SLOT) + ")+", NUM_SLOT, rep)
    return rep


def build_entry(req_ids, org_names=(), exclude_projects=(), option_share=OPTION_SHARE,
                common_share=COMMON_SHARE) -> dict | None:
    """명칭 묶음의 요구사항들 → 표준 요구사항. 세부내용이 있는 기관이 MIN_ORGS 곳 미만이면 None.
    exclude_projects: 빼고 볼 사업 (검증에서 정답 사업). option_share·common_share: 동향 요구사항은 0·1.01 (모두 선택)"""
    reqs = list(Requirement.objects.filter(pk__in=list(req_ids)).exclude(project_id__in=list(exclude_projects))
                .values("id", "project_id", "name", "category", "req_id", "definition", "detail", "output"))
    org_of = {pk: normalize_org(demand or org) or f"사업{pk}" for pk, org, demand in
              Project.objects.filter(pk__in={r["project_id"] for r in reqs}).values_list("pk", "org", "demand_org")}
    for r in reqs:
        r["org"] = org_of[r["project_id"]]
    with_detail = {r["org"] for r in reqs if r["detail"].strip()}
    if len(with_detail) < MIN_ORGS:
        return None
    orgs = _org_pattern(org_names)
    rows, positions, levels = [], defaultdict(list), defaultdict(list)
    for r in reqs:
        items = split_items(r["detail"])
        for i, (text, level) in enumerate(items):
            rows.append({"id": None, "project_id": r["org"], "name": text, "category": "", "req_id": "",
                         "detail": ""})
            positions[text].append(i / max(len(items) - 1, 1))
            levels[text].append(level)
    n = len(with_detail)
    items = []
    for c in gaps.cluster_rows(rows):
        k = len(c["projects"])
        share = k / n
        if share < option_share or k < 2:
            continue
        text = _rep(Counter(c["names"]), orgs)
        if not text:
            continue
        pos = mean(p for s in c["names"] for p in positions[s])
        lv = Counter(v for s in c["names"] for v in levels[s]).most_common(1)[0][0]
        items.append({"text": text, "n": k, "share": round(share, 3), "common": share >= common_share,
                      "level": lv, "pos": round(pos, 3)})
    keep = sorted(items, key=lambda x: (not x["common"], -x["n"]))[:MAX_ITEMS]
    keep.sort(key=lambda x: x["pos"])
    projects = {r["project_id"] for r in reqs}
    orgs_all = {r["org"] for r in reqs}
    names = Counter(r["name"].strip() for r in reqs if r["name"].strip())
    defs = Counter(re.sub(r"\s+", " ", r["definition"]).strip() for r in reqs
                   if r["definition"].strip() and not (orgs and orgs.search(r["definition"])))
    outs = Counter(o for org in orgs_all for o in {o.strip() for r in reqs if r["org"] == org
                                                    for o in re.split(r"[,，/]", r["output"] or "") if len(o.strip()) >= 2})
    cats = Counter(gaps.category_of(Requirement(category=r["category"], req_id=r["req_id"])) for r in reqs)
    return {
        "name": max(names.items(), key=lambda kv: (kv[1], -len(kv[0])))[0] if names else "",
        "category": cats.most_common(1)[0][0],
        "definition": defs.most_common(1)[0][0] if defs and defs.most_common(1)[0][1] >= 2 else "",
        "outputs": [o for o, c in sorted(outs.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
                    if c >= max(2, len(orgs_all) * 0.2)],   # 같은 수면 이름 차례 (집합 순서에 따라 바뀌지 않게)
        "items": keep,
        "n_projects": len(projects), "n_orgs": len(orgs_all), "n_with_detail": n,
    }


def representative(req_ids, render) -> int | None:
    """명칭 묶음에서 세부내용을 가져올 요구사항 한 건: 다른 기관들과 겹치는 항목이 가장 많은 것.
    render(세부내용) → 초안에 실제로 들어갈 글 (뒤가 잘리므로 잘린 글로 비교).
    점수 = 정밀(그 글의 항목마다 다른 기관 중 같은 항목이 있는 비율의 평균)과 재현(묶음의 공통 정도 중 그 글이 담은 몫)의 조화평균.
    겹치는 것이 하나도 없으면(한 기관뿐 등) None"""
    reqs = [r for r in Requirement.objects.filter(pk__in=list(req_ids)).order_by("pk")
            .values("id", "project_id", "detail") if r["detail"].strip()]
    org_of = {pk: normalize_org(demand or org) or f"사업{pk}" for pk, org, demand in
              Project.objects.filter(pk__in={r["project_id"] for r in reqs}).values_list("pk", "org", "demand_org")}
    others = len(set(org_of.values())) - 1
    if others < 1:
        return None
    keys, rows = {}, []
    for r in reqs:
        items = (gaps.normalize(t) for t, _ in split_items(render(r["detail"])))
        keys[r["id"]] = [k for k in dict.fromkeys(items) if len(k) >= 4]
        rows += [{"id": None, "project_id": org_of[r["project_id"]], "name": k, "category": "", "req_id": "",
                  "detail": ""} for k in keys[r["id"]]]
    clusters = gaps.cluster_rows(rows)
    support = {name: c["projects"] for c in clusters for name in c["names"]}
    best, score = None, 0.0
    for r in reqs:
        me, mine = org_of[r["project_id"]], keys[r["id"]]
        if not mine:
            continue
        shares = [len(support.get(k, set()) - {me}) / others for k in mine]
        precision = sum(shares) / len(shares)
        total = sum(len(c["projects"] - {me}) / others for c in clusters) or 1
        recall = min(sum(shares) / total, 1.0)
        f = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        if f > score:
            best, score = r["id"], f
    return best


def render(entry: dict, optional: bool = False, bullet: str = "○", sub_bullet: str = "-") -> str:
    """사전 항목 → 세부내용 글 (공통 항목, optional 이면 선택 항목도)"""
    lines = []
    for it in entry["items"]:
        if it["common"] or optional:
            lines.append(f"  {sub_bullet} {it['text']}" if it["level"] else f"{bullet} {it['text']}")
    return "\n".join(lines)


def blocks(entry, profile=None, optional=False) -> list[str]:
    """체크 목록에 보일 항목 글 (공통 또는 선택만). entry: StdRequirement 또는 build_entry 결과"""
    items = entry["items"] if isinstance(entry, dict) else entry.items
    bullet, sub = (profile.bullet, profile.sub_bullet) if profile else ("○", "-")
    out, parent_in = [], False
    for x in items:
        mine = bool(x["common"]) != optional
        if not x["level"]:
            parent_in = mine
        if mine:   # 상위 항목이 안 들어가는 하위 항목은 한 항목으로 (붙을 곳이 없으므로)
            out.append(f"  {sub} {x['text']}" if x["level"] and parent_in else f"{bullet} {x['text']}")
    return out


def useful_definition(entry) -> str:
    """정의가 이름을 되풀이만 하면('근태관리' → '근태관리') 쓰지 않음"""
    d, n = gaps.normalize(entry.definition), gaps.normalize(entry.name)
    return entry.definition if d and d != n and not (d.startswith(n) and len(d) - len(n) <= 6) else ""


class Index:
    """분야의 사전에서 이름으로 찾기. 마법사가 초안을 만들 때 한 번 만들어 여러 번 씀"""

    def __init__(self, field: str = ""):
        qs = StdRequirement.objects.exclude(status=StdRequirement.Status.HIDDEN).exclude(field=THEME_FIELD)
        if field:
            qs = qs.filter(field=field)
        self.rows = [(pk, key, gaps.normalize(name), cat, st == StdRequirement.Status.REVIEWED, n)
                     for pk, key, name, cat, st, n in qs.values_list("pk", "key", "name", "category", "status", "n_orgs")]

    def find(self, name: str, category: str = "") -> "StdRequirement | None":
        """명칭 유사도 gaps.SAME 이상 중 같은 분류·검토 완료·유사도·기관 수 순으로 첫째"""
        key = gaps.normalize(name)
        if len(key) < 2:
            return None
        best, score = None, None
        for pk, k, n, cat, reviewed, orgs in self.rows:
            sim = max(gaps.similarity(key, k), gaps.similarity(key, n))
            if sim < gaps.SAME:
                continue
            rank = (cat == category, reviewed, round(sim, 2), orgs)
            if score is None or rank > score:
                best, score = pk, rank
        return StdRequirement.objects.get(pk=best) if best else None


def rename_rows(rows) -> None:
    """사전에서 이름을 고친 항목(검토 완료·Claude 정리)이면 마법사 후보 이름을 그 이름으로 (원래 이름은 r['orig_name']).
    수집한 제안요청서 원문(Requirement.name)은 그대로 둠 — 검색·동향·사업 화면은 실제 문구.
    후보가 그 사전 항목의 묶음 자체(정규화 이름 = 묶음 키)일 때만: attach 가 다른 요구사항 묶음에 사전 항목을 붙이는 경우가 있어
    ('구성관리' 후보에 '예산편성 관리' 항목) 이름까지 바꾸면 다른 요구사항이 사라짐. 2026-12-14 '품질관리(기술부문) 요구사항 명세'"""
    rows = [r for r in rows if r.get("std")]
    named = {pk: (key, name) for pk, key, name in StdRequirement.objects.filter(
        pk__in={r["std"] for r in rows},
        status__in=[StdRequirement.Status.REVIEWED, StdRequirement.Status.DRAFTED]).values_list("pk", "key", "name")}
    for r in rows:
        key, name = named.get(r["std"], (None, None))
        if name and gaps.normalize(r["name"]) == key and gaps.normalize(name) != key:
            r["orig_name"], r["name"] = r["name"], name


def member_keys(field: str) -> dict:
    """요구사항 id → 그 분야의 명칭 묶음 대표 (build_std_reqs 와 같은 묶음, gaps 캐시를 씀)"""
    res = gaps.common([field], "", min_biz=gaps.MIN_POOL)
    return {m: it["key"] for it in res["items"] for m in it.get("members", ())}


def majority_key(mine: list, std: dict, name: str, std_names: dict | None = None) -> str | None:
    """후보의 요구사항들이 가장 많이 든 분야 묶음 키. 사전 항목이 있는 묶음만 세지 않음 (2026-12-14):
    예전엔 사전 있는 묶음끼리만 세어 소수가 이김 — '보안관리지침 준수' 후보(96% 가 같은 이름 묶음, 사전 없음)에 4% 뿐인
    '하도급 관리' 항목이 붙어 그 세부내용이 들어감. 전체 후보의 45/668 건이 이랬음.
    가장 많은 묶음이 여럿(동률)이면 사전 항목이 있고 그 항목 이름(std_names: 키 → 이름, 없으면 키)이 후보와 정말 비슷한 것
    (_close: 양쪽 겹침 gaps.HAVE 이상이거나 한쪽이 다른 쪽에 그대로 들어감). gaps.similarity 의 '한쪽 포함'은 글자 순서를 안 봐서
    '시스템관리' 후보가 '전자문서관리시스템' 요구사항을 끌어와 'ECM 전자문서 관리 시스템' 항목과 동률이 됨 (2026-12-14)"""
    votes = Counter(mine)
    top = max(votes.values())
    tied = [k for k, n in votes.items() if n == top]
    if len(tied) == 1:
        return tied[0]
    norm = gaps.normalize(name)
    good = [(gaps.similarity(norm, n), k) for k in tied if k in std
            if _close(norm, n := gaps.normalize((std_names or {}).get(k, k)))]
    return max(good)[1] if good else None


def _close(a: str, b: str) -> bool:
    """두 정규화 이름이 같은 요구사항으로 볼 만큼 비슷한지: 글자 두 개씩 양쪽 겹침(자카드) gaps.HAVE 이상, 또는 한쪽이 다른 쪽 안에 그대로"""
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    ga, gb = gaps._bigrams(a), gaps._bigrams(b)
    return bool(ga and gb) and len(ga & gb) / len(ga | gb) >= gaps.HAVE


def attach(rows, field: str) -> None:
    """마법사 후보 행마다 사전 항목 pk 를 붙임 (r['std'], 없으면 None).
    행의 요구사항들(members)이 분야 묶음 어디에 들었는지로 찾아 이름이 비슷한 다른 요구사항('예산편성관리'·'예산관리')과
    헷갈리지 않음. 분야 묶음은 있는데 사전 항목이 없으면(기관이 적거나 공통 항목이 없어 안 만든 것) 붙이지 않음 —
    이름으로 찾으면 '변경관리'→'유지관리 투입인력 관리'처럼 다른 요구사항이 붙음. 분야 묶음에 아예 없을 때만 이름으로 (Index.find)"""
    rows = list(rows)
    if not rows:
        return
    keys = member_keys(field)
    live = StdRequirement.objects.filter(field=field).exclude(status=StdRequirement.Status.HIDDEN)
    std = dict(live.values_list("key", "pk"))
    std_names = dict(live.values_list("key", "name"))
    index = None
    for r in rows:
        mine = [keys[m] for m in r.get("members", ()) if m in keys]
        if mine:
            r["std"] = std.get(majority_key(mine, std, r["name"], std_names))
            continue
        index = index or Index(field)
        e = index.find(r["name"], r.get("category", ""))
        r["std"] = e.pk if e else None


# ---------------------------------------------------------------- 반기별 비율, 동향 요구사항

THEME_FIELD = "동향"
# 동향 주제 (이름: 요구사항 이름·정의·세부내용에서 찾는 말). 뉴스 동향 용어(hotterms) 중 제안요청서에 쓰이기 시작한 것을 골라 둠.
# 뉴스에만 있고 제안요청서에 아직 없는 용어(PQC 등)는 마법사에 '검토 후보' 글로만 보임 (news_only)
THEMES = {
    "생성형 AI": r"생성형|(?<![A-Za-z])(?:LLM|GPT)|거대언어",
    "RAG·지식검색": r"(?<![A-Za-z])RAG(?![A-Za-z])|검색증강|지식베이스|지식검색",
    "AI 상담·챗봇": r"챗봇|chatbot|AI ?상담",
    "AI 에이전트": r"AI ?에이전트|에이전틱|AI ?Agent",
    "OCR·문서인식": r"(?<![A-Za-z])OCR(?![A-Za-z])|문서인식|광학문자",
    "클라우드 네이티브·MSA": r"클라우드 ?네이티브|(?<![A-Za-z])MSA(?![A-Za-z])|마이크로서비스|쿠버네티스",
    "개인정보 가명처리": r"가명처리|가명정보|비식별",
    "간편인증·모바일 신분증": r"간편인증|간편 인증|디지털원패스|모바일 신분증",
}
# '늘어나는': 앞 두 반기에는 드물고(RISE_FROM 이하) 최근 두 반기가 모두 앞 두 반기보다 높으며, 평균이 RISE_RATIO 배·RISE_GAP 이상
# 늘고, 최근 두 반기에 실제로 RISE_HITS 곳 이상 나온 것. 반기 사업이 20여 곳이면 한 곳이 4%p 라 느슨하면 잡음만 잡힘
RISE_FROM = 0.10
RISE_RATIO = 1.8
RISE_GAP = 0.04
RISE_HITS = 6
MIN_HALF = 20       # 사업이 이보다 적은 반기는 비율을 내지 않음


def half(d) -> str:
    return f"{d.year}H{1 if d.month <= 6 else 2}" if d else ""


def series(pids, pool_halves: dict) -> dict:
    """pids: 그 요구사항이 있는 사업, pool_halves: {사업 pk: 반기} → {반기: 비율} (사업 MIN_HALF 곳 이상 반기만)"""
    total, hit = Counter(pool_halves.values()), Counter(pool_halves[p] for p in pids if p in pool_halves)
    return {h: round(hit[h] / n, 3) for h, n in sorted(total.items()) if h and n >= MIN_HALF}


def late_hits(pids, pool_halves: dict, trend: dict) -> int:
    """최근 두 반기(trend 의 마지막 둘)에 그 요구사항이 나온 사업 수"""
    last = set(list(trend)[-2:])
    return sum(pool_halves.get(p) in last for p in set(pids))


def is_rising(trend: dict, hits: int | None = None) -> bool:
    """앞 두 반기와 최근 두 반기를 비교 (반기가 넷 미만이면 판단하지 않음). hits: late_hits (None 이면 보지 않음)"""
    vals = list(trend.values())
    if len(vals) < 4:
        return False
    early, late = vals[:2], vals[-2:]
    return (max(early) <= RISE_FROM and min(late) > max(early) and mean(late) >= mean(early) * RISE_RATIO
            and mean(late) - mean(early) >= RISE_GAP and (hits is None or hits >= RISE_HITS))


def label(h: str) -> str:
    """'2025H1' → '25 상반기'"""
    return f"{h[2:4]} {'상' if h.endswith('1') else '하'}반기" if h else ""


def build_themes(org_names=(), themes=None) -> list[dict]:
    """동향 주제마다 요구사항 하나: [{theme, key, entry, trend, rising}]. 이름에 주제 말이 든 요구사항으로 항목을 만들고,
    반기별 비율은 이름·정의·세부내용에 주제 말이 든 사업으로 셈 (요구사항이 저장된 모든 사업이 분모)"""
    themes = themes or THEMES
    pats = {t: re.compile(p, re.I) for t, p in themes.items()}
    pool = {pk: half(d) for pk, d in Project.objects.filter(requirements__isnull=False).distinct()
            .values_list("pk", "first_seen")}
    named, mentioned = defaultdict(list), defaultdict(set)
    for rid, pid, name, definition, detail in (Requirement.objects.values_list(
            "id", "project_id", "name", "definition", "detail").iterator(chunk_size=5000)):
        for t, pat in pats.items():
            if pat.search(name or ""):
                named[t].append(rid)
                mentioned[t].add(pid)
            elif pat.search(definition or "") or pat.search(detail or ""):
                mentioned[t].add(pid)
    out = []
    for t in themes:
        e = build_entry(named[t], org_names, option_share=0, common_share=1.01) if named[t] else None
        if not e or not e["items"]:
            continue
        e["name"] = f"{t} 도입"
        e["definition"] = f"{t} 관련 기능 (최근 제안요청서 {e['n_orgs']}개 기관이 요구)"
        e["items"].sort(key=lambda x: (-x["n"], x["pos"]))   # 모두 선택 항목이라 여러 기관에 나온 것부터
        for x in e["items"]:
            x["level"] = 0   # 순서를 바꾸어 상위 항목과 떨어지므로 하위 항목도 한 항목으로
        tr = series(mentioned[t], pool)
        out.append({"theme": t, "key": gaps.normalize(t), "entry": e, "trend": tr,
                    "rising": is_rising(tr, late_hits(mentioned[t], pool, tr)),
                    "pool_n": len(pool)})
    return out


def news_only(min_articles: int = 3) -> list[str]:
    """뉴스 동향 용어 중 제안요청서 요구사항(이름·세부내용)에 아직 거의 안 나오는 것 (마법사 '검토 후보')"""
    from .models import HotTerm
    covered = [re.compile(p, re.I) for p in THEMES.values()]
    names = "\n".join(Requirement.objects.values_list("name", flat=True).distinct())   # 용어마다 DB 를 찾지 않고 한 번에
    out = []
    for h in HotTerm.objects.exclude(status=HotTerm.Status.IGNORED).filter(articles__gte=min_articles).order_by("-articles"):
        words = [glossary.bare(w.strip()) for w in [h.name, *(h.aliases or "").split("|")] if w.strip()]
        if any(p.search(w) for p in covered for w in words):
            continue
        if not re.search("|".join(re.escape(w) for w in words), names, re.I):
            out.append(h.name)
    return out[:12]


TREND_SHOW = 10   # 마법사 '최근 늘어나는 요구사항'에 보이는 분야 요구사항 수


def trend_rows(field: str, exclude=()) -> list[dict]:
    """마법사 4단계 '최근 늘어나는 요구사항 (선택)': 그 분야에서 늘어나는 사전 항목 + 동향 요구사항(늘어나는 주제 먼저).
    exclude: 이미 위 후보 목록에 있는 사전 항목 pk. 처음엔 체크하지 않음 (근거를 보고 사람이 고름)"""
    shown = StdRequirement.objects.exclude(status=StdRequirement.Status.HIDDEN)
    rising = [e for e in shown.filter(field=field, rising=True).exclude(pk__in=list(exclude))]
    rising.sort(key=lambda e: (-(list(e.trend.values())[-1] if e.trend else 0), e.name))
    themes = sorted(shown.filter(field=THEME_FIELD), key=lambda e: (not e.rising, -e.n_orgs, e.name))
    rows = []
    for e in rising[:TREND_SHOW] + themes:
        vals = list(e.trend.items())
        rows.append({"pk": e.pk, "name": e.name, "theme": e.theme, "category": e.category, "rising": e.rising,
                     "n_orgs": e.n_orgs, "reviewed": e.status == StdRequirement.Status.REVIEWED,
                     "status": e.get_status_display(),
                     "series": [(label(h), round(v * 100)) for h, v in vals],
                     "items": [x["text"] for x in sorted(e.items, key=lambda x: -x["n"]) if not x["level"]][:3]})
    return rows


def news_candidates() -> list[str]:
    """news_only 를 한 시간 캐시 (용어마다 요구사항 전체를 찾으므로)"""
    from django.core.cache import cache
    got = cache.get("stdreq:news_only")
    if got is None:
        got = news_only()
        cache.set("stdreq:news_only", got, 3600)
    return got


# ---------------------------------------------------------------- 사람 검토 (관리 화면 /manage/std-reqs/)

# 분야마다 기관 수 많은 순 이 수만큼 + 동향 요구사항 전부를 '검토 대상'으로 (많이 쓰이는 것부터 사람이 확인).
# 분야를 가리지 않고 고르면 사업이 많은 경영지원이 대부분을 차지해 ERP·업무포털 사전은 거의 검토되지 않음
REVIEW_TOP = 20


def review_targets() -> set:
    shown = StdRequirement.objects.exclude(status=StdRequirement.Status.HIDDEN)
    fields = shown.exclude(field=THEME_FIELD).values_list("field", flat=True).distinct()
    out = set(StdRequirement.objects.filter(field=THEME_FIELD).values_list("pk", flat=True))
    for f in fields:
        out.update(shown.filter(field=f).order_by("-n_orgs", "name").values_list("pk", flat=True)[:REVIEW_TOP])
    return out


def items_text(entry, common: bool) -> str:
    """편집 칸의 글: 한 줄에 한 항목, 하위 항목은 '- ' 로 시작"""
    return "\n".join(("- " if x["level"] else "") + x["text"] for x in entry.items if bool(x["common"]) == common)


def parse_items(common_text: str, option_text: str, old: list) -> list:
    """편집 칸 → items. 고치지 않은 줄은 기관 수(n)·비율을 그대로 두고, 새로 쓴 줄은 0 (사람이 넣은 항목)"""
    before = {x["text"]: x for x in old}
    out = []
    for common, text in ((True, common_text), (False, option_text)):
        for line in (text or "").splitlines():
            line = line.strip()
            level = 1 if re.match(r"^-\s", line) else 0
            line = re.sub(r"^-\s+", "", line).strip()
            if not line:
                continue
            prev = before.get(line, {})
            out.append({"text": line[:500], "n": prev.get("n", 0), "share": prev.get("share", 0), "common": common,
                        "level": level, "pos": len(out)})
    return out
