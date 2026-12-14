"""누락 요구사항 점검: 초안에는 없는데 비슷한 다른 사업에는 많이 있는 요구사항 찾기.

1. 초안의 분야 = classify_fields(대상 시스템 + 사업명)
2. 비교 대상 = 요구사항이 저장된 사업 중 분야가 겹치고 사업유형(신규 구축 등)이 같은 사업
   (적으면 분야만 같은 사업 → 요구사항 있는 전체 사업 순으로 넓힘)
3. 요구사항 명칭을 정규화하고 글자 두 개씩(bigram) 겹침으로 같은 것끼리 묶음
4. 묶음마다 '몇 개 사업에 있는지'(사업 수, 같은 사업 안 중복은 한 번)를 세고, 초안 항목과 비슷하면 뺌
"""
import hashlib
import re

from django.core.cache import cache
from django.db.models import Count, Max, Sum
from django.db.models.functions import Length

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


def _ordered_common(a: str, b: str, cap: int) -> int:
    """두 이름의 글자 두 개씩을 같은 순서로 몇 개 공유하는지 (bigram 열의 최장 공통 부분열). 최대 cap"""
    sa = [a[i:i + 2] for i in range(len(a) - 1)]
    sb = [b[i:i + 2] for i in range(len(b) - 1)]
    prev = [0] * (len(sb) + 1)
    for x in sa:
        cur = [0]
        for j, y in enumerate(sb):
            cur.append(prev[j] + 1 if x == y else max(prev[j + 1], cur[j]))
        prev = cur
    return min(prev[-1], cap)


def _contain(a: str, b: str, inter: int, la: int, lb: int) -> float:
    """한쪽 포함 점수: 짧은 쪽 bigram 중 긴 쪽과 겹치는 비율 × 0.9 (둘 다 4글자 이상일 때만).
    겹치는 bigram 을 **같은 순서로** 셈 (2026-12-14): 예전엔 순서를 안 봐 '시스템관리'(시스·스템·관리)가
    '전자문서관리시스템'과 0.675 로 같은 요구사항이 됨 → 이제 같은 순서는 시스·스템 2개라 0.45"""
    if min(len(a), len(b)) < 4:
        return 0.0
    if inter * 0.9 / min(la, lb) >= HAVE:   # 기준을 넘을 수 있는 것만 순서를 봄 (느린 계산이라)
        inter = _ordered_common(a, b, inter)
    return inter / min(la, lb) * 0.9


def similarity(a: str, b: str) -> float:
    """정규화한 두 명칭의 유사도 (bigram 자카드, 한쪽이 다른 쪽에 같은 순서로 포함되면 높게)"""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ba, bb = _bigrams(a), _bigrams(b)
    inter = len(ba & bb)
    if not inter:
        return 0.0
    jac = inter / len(ba | bb)
    return max(jac, _contain(a, b, inter, len(ba), len(bb)))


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


def pool(fields: list[str], biz_type: str = "", min_biz: int = MIN_POOL, exclude=()):
    """비교 대상 사업과 범위: 'field_biz'(분야+사업유형, min_biz 이상) → 'field'(분야만) → 'all'(전체) 중 첫 범위.
    exclude: 빼고 볼 사업 pk (마법사 검증에서 정답으로 떼어 둔 사업)"""
    projects = list(Project.objects.filter(requirements__isnull=False).exclude(pk__in=list(exclude)).distinct())
    wanted = set(fields) - {OTHER}
    same = [p for p in projects if wanted & set(p.fields or [])] if wanted else []
    if biz_type and biz_type != OTHER:
        both = [p for p in same if p.biz_type == biz_type]
        if len(both) >= max(min_biz, MIN_POOL):
            return both, "field_biz"
    if len(same) >= MIN_POOL:
        return same, "field"
    return projects, "all"


def cluster_rows(rows) -> list[dict]:
    """요구사항 행들을 명칭 유사도로 묶음. 각 행은 앞에서 만든 묶음 중 대표와 SAME 이상 비슷한 첫 묶음에 들어가고,
    없으면 새 묶음의 대표가 됨. bigram → 묶음 색인으로 겹치는 글자가 있는 묶음만 비교함 (결과는 전부 비교할 때와 같음)"""
    clusters, sizes, index = [], [], {}   # sizes[k] = (대표 bigram 수, 대표 글자 수), index[bigram] = [묶음 번호...]
    for r in rows:
        norm = normalize(r["name"])
        if len(norm) < 2:
            continue
        grams = _bigrams(norm)
        la, n = len(grams), len(norm)
        inter = {}
        for g in grams:
            for k in index.get(g, ()):
                inter[k] = inter.get(k, 0) + 1
        hit = None
        for k in sorted(inter):
            if clusters[k]["rep"] == norm:
                hit = k
                break
            i = inter[k]
            lb, m = sizes[k]
            jac = i / (la + lb - i)
            # 한쪽 포함은 similarity 와 같은 계산 (순서까지 봄). 자카드로 이미 넘으면 볼 필요 없음
            sim = jac if jac >= SAME else max(jac, _contain(norm, clusters[k]["rep"], i, la, lb))
            if sim >= SAME:
                hit = k
                break
        if hit is None:
            hit = len(clusters)
            clusters.append({"rep": norm, "names": {}, "projects": set(), "cats": {}, "ex": {}, "rids": {}, "members": []})
            sizes.append((la, n))
            for g in grams:
                index.setdefault(g, []).append(hit)
        c = clusters[hit]
        name = r["name"].strip()
        c["names"][name] = c["names"].get(name, 0) + 1
        c["projects"].add(r["project_id"])
        cat = category_of(Requirement(category=r["category"], req_id=r["req_id"]))
        c["cats"][cat] = c["cats"].get(cat, 0) + 1
        if r["detail"] and r["project_id"] not in c["ex"]:
            c["ex"][r["project_id"]] = r["detail"].strip()[:300]
        if r["detail"] and "id" in r:   # 이름별로 세부내용이 있는 요구사항 하나 (마법사가 세부내용을 가져올 때 씀)
            c["rids"].setdefault(name, r["id"])
        if r.get("id"):   # 묶음의 요구사항 전부 (표준 요구사항 사전 stdreq 이 세부 항목을 모을 때 씀)
            c["members"].append(r["id"])
    return clusters


CACHE_SECONDS = 6 * 3600
_VERSION_KEY = "gaps:req-version"


def bump_version():
    """요구사항을 직접 고쳤을 때 묶음 캐시를 버리게 함 (개수·최대 번호로는 모르는 변경)"""
    try:
        cache.incr(_VERSION_KEY)
    except ValueError:
        cache.set(_VERSION_KEY, 1, None)


def _clusters(pks) -> list[dict]:
    """비교 대상 사업들의 요구사항 묶음. 대상 사업·요구사항 개수·최대 번호·명칭 길이 합·고침 버전이 같으면 캐시에서 씀"""
    qs = Requirement.objects.filter(project_id__in=pks).exclude(name="")
    # 다른 프로세스(import_rfps 등)에서 다시 파싱하면 이 서버의 버전 번호는 안 바뀌므로 명칭 길이 합도 같이 봄
    agg = qs.aggregate(n=Count("id"), top=Max("id"), chars=Sum(Length("name")))
    sig = f"{sorted(pks)}|{agg['n']}|{agg['top']}|{agg['chars']}|{cache.get(_VERSION_KEY, 0)}"
    key = "gaps:clusters:v4:" + hashlib.sha1(sig.encode()).hexdigest()   # v4: 한쪽 포함을 순서까지 봄 (2026-12-14)
    got = cache.get(key)
    if got is None:
        got = cluster_rows(qs.values("id", "project_id", "name", "category", "req_id", "detail").iterator(chunk_size=5000))
        cache.set(key, got, CACHE_SECONDS)
    return got


def common(fields: list[str], biz_type: str = "", have=(), dismissed=(), min_biz: int = MIN_POOL, exclude=()) -> dict:
    """비교 대상 사업들에 MIN_SUPPORT 곳 이상 나오는 요구사항 묶음 (have 와 비슷한 것·dismissed 는 뺌). 많은 순"""
    projects, scope = pool(fields, biz_type, min_biz, exclude)
    pmap = {p.pk: p for p in projects}
    have = [normalize(h) for h in have]
    dismissed = set(dismissed)
    items = []
    for c in _clusters(list(pmap)):
        n = len(c["projects"])
        if n < MIN_SUPPORT or c["rep"] in dismissed:
            continue
        if any(similarity(c["rep"], h) >= HAVE for h in have):
            continue
        shown = max(c["names"].items(), key=lambda kv: (kv[1], -len(kv[0])))[0]
        items.append({
            "key": c["rep"], "name": shown, "n_projects": n,
            "category": max(c["cats"].items(), key=lambda kv: kv[1])[0],
            "projects": [pmap[pk] for pk in sorted(c["projects"])[:3]],   # 집합 순서는 캐시를 거치면 바뀔 수 있어 정렬
            "examples": [(pmap[pk].name, d) for pk, d in list(c["ex"].items())[:2]],
            # 세부내용을 가져올 요구사항: 화면에 보이는 이름과 같은 것, 없으면 아무거나
            "rid": c["rids"].get(shown) or next(iter(c["rids"].values()), None),
            "pids": c["projects"],   # 이 요구사항이 있는 비교 사업 pk 전부 (마법사: 이름이 비슷한 사업에 있는지)
            "members": c["members"],   # 묶음의 요구사항 pk 전부 (stdreq)
        })
    items.sort(key=lambda i: (-i["n_projects"], i["name"]))
    return {"fields": fields, "biz_type": biz_type, "scope": scope, "pool_n": len(projects),
            "pool_names": {p.pk: p.name for p in projects},
            "min_pool": max(min_biz, MIN_POOL),
            "items": items, "total": len(items)}


def find_gaps(draft) -> dict:
    return common(draft_fields(draft), draft.biz_type, [i.name for i in draft.items.all()], draft.dismissed_gaps or [])
