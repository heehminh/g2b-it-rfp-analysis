"""누락 요구사항 점검: 초안에는 없는데 비슷한 다른 사업에는 많이 있는 요구사항 찾기.

1. 초안의 분야 = classify_fields(대상 시스템 + 사업명)
2. 비교 대상 = 요구사항이 저장된 사업 중 분야가 겹치는 사업 (적으면 요구사항 있는 전체 사업으로 넓힘)
3. 요구사항 명칭을 정규화하고 글자 두 개씩(bigram) 겹침으로 같은 것끼리 묶음
4. 묶음마다 '몇 개 사업에 있는지'(사업 수, 같은 사업 안 중복은 한 번)를 세고, 초안 항목과 비슷하면 뺌
"""
import re

from .classify import classify_fields
from .classify.rules import DRAFT_FIELDS, OTHER
from .models import Project, ReqCategory, Requirement

MIN_POOL = 3        # 같은 분야 사업이 이보다 적으면 전체로 넓힘
MIN_SUPPORT = 2     # 이 수 이상의 사업에 있어야 후보
SAME = 0.6          # 두 명칭을 같은 요구사항으로 묶는 bigram 유사도
HAVE = 0.5          # 초안 항목과 이 이상 비슷하면 이미 있는 것으로 봄
MAX_ITEMS = 40      # 화면에서 분류별로 자르는 개수

_BRACKET = re.compile(r"[\(\[（【<][^)\]）】>]*[\)\]）】>]")
_NOISE = re.compile(r"[^0-9A-Za-z가-힣]")
_LEAD_NO = re.compile(r"^\s*(?:\d+[.)]|[①-⑳]|[가-하][.)])\s*")
_LABEL = {re.sub(r"\s+", "", label): value for value, label in ReqCategory.choices}


def normalize(name: str) -> str:
    s = _LEAD_NO.sub("", name or "")
    s = _BRACKET.sub("", s)
    return _NOISE.sub("", s).lower()


def _bigrams(s: str) -> set:
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else ({s} if s else set())


def similarity(a: str, b: str) -> float:
    """정규화한 두 명칭의 유사도 (bigram 자카드, 한쪽이 다른 쪽에 포함되면 높게)"""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ba, bb = _bigrams(a), _bigrams(b)
    inter = len(ba & bb)
    if not inter:
        return 0.0
    jac = inter / len(ba | bb)
    contain = inter / min(len(ba), len(bb))
    return max(jac, contain * 0.9 if min(len(a), len(b)) >= 4 else 0.0)


def category_of(req: Requirement) -> str:
    """저장된 요구사항의 분류 → ReqCategory 코드 (분류 글자 → 고유번호 앞 글자 → 기능)"""
    c = _LABEL.get(re.sub(r"\s+", "", req.category or ""))
    if c:
        return c
    pre = re.match(r"[A-Za-z]{3}", req.req_id or "")
    if pre and pre.group(0).upper() in ReqCategory.values:
        return pre.group(0).upper()
    return ReqCategory.SFR


def draft_fields(draft) -> list[str]:
    if draft.system in DRAFT_FIELDS:   # 초안은 3개 분야 중 하나로 고르므로 분류를 추측하지 않고 그대로 씀
        return [draft.system]
    return classify_fields(f"{draft.system} {draft.title}")


def _pool(fields: list[str]):
    projects = list(Project.objects.filter(requirements__isnull=False).distinct())
    wanted = set(fields) - {OTHER}
    same = [p for p in projects if wanted & set(p.fields or [])] if wanted else []
    if len(same) >= MIN_POOL:
        return same, "field"
    return projects, "all"


def find_gaps(draft) -> dict:
    fields = draft_fields(draft)
    projects, scope = _pool(fields)
    pmap = {p.pk: p for p in projects}
    have = [normalize(i.name) for i in draft.items.all()]
    dismissed = set(draft.dismissed_gaps or [])

    clusters = []  # {"rep": 정규화 대표, "names": Counter-like dict, "projects": {pk}, "cat": {}, "ex": [...]}
    rows = Requirement.objects.filter(project_id__in=pmap).exclude(name="").values(
        "project_id", "name", "category", "req_id", "detail")
    for r in rows:
        norm = normalize(r["name"])
        if len(norm) < 2:
            continue
        for c in clusters:
            if similarity(norm, c["rep"]) >= SAME:
                break
        else:
            c = {"rep": norm, "names": {}, "projects": set(), "cats": {}, "ex": {}}
            clusters.append(c)
        c["names"][r["name"].strip()] = c["names"].get(r["name"].strip(), 0) + 1
        c["projects"].add(r["project_id"])
        cat = category_of(Requirement(category=r["category"], req_id=r["req_id"]))
        c["cats"][cat] = c["cats"].get(cat, 0) + 1
        if r["detail"] and r["project_id"] not in c["ex"]:
            c["ex"][r["project_id"]] = r["detail"].strip()[:300]

    items = []
    for c in clusters:
        n = len(c["projects"])
        if n < MIN_SUPPORT or c["rep"] in dismissed:
            continue
        if any(similarity(c["rep"], h) >= HAVE for h in have):
            continue
        shown = max(c["names"].items(), key=lambda kv: (kv[1], -len(kv[0])))[0]
        items.append({
            "key": c["rep"], "name": shown, "n_projects": n,
            "category": max(c["cats"].items(), key=lambda kv: kv[1])[0],
            "projects": [pmap[pk] for pk in list(c["projects"])[:3]],
            "examples": [(pmap[pk].name, d) for pk, d in list(c["ex"].items())[:2]],
        })
    items.sort(key=lambda i: (-i["n_projects"], i["name"]))
    return {"fields": fields, "scope": scope, "pool_n": len(projects), "min_pool": MIN_POOL, "items": items, "total": len(items)}
