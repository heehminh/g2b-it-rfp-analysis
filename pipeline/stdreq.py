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
"""
import re
from collections import Counter, defaultdict
from statistics import mean

from . import gaps
from .models import Project, Requirement
from .store import normalize_org

COMMON_SHARE = 0.5    # 세부내용이 있는 사업 중 이 비율 이상에 나오면 공통 항목
OPTION_SHARE = 0.2    # 이 비율 이상(그리고 두 곳 이상)이면 선택 항목
MIN_ORGS = 3          # 세부내용이 있는 기관이 이보다 적은 묶음은 사전에 넣지 않음
MAX_ITEMS = 25        # 항목 수 상한 (공통 먼저)
NUM_SLOT = "[수치]"

# 줄 안의 글머리: 앞이 줄 처음이거나 빈칸일 때만 (낱말 안의 '-'·'·' 는 그대로)
_TOP = r"[·○◦□■❍￮◯●①-⑳]|ㅇ(?=\s)|\d{1,2}\)(?=\s)|[가-하]\)(?=\s)|\(\d{1,2}\)(?=\s)"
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


def build_entry(req_ids, org_names=(), exclude_projects=()) -> dict | None:
    """명칭 묶음의 요구사항들 → 표준 요구사항. 세부내용이 있는 기관이 MIN_ORGS 곳 미만이면 None.
    exclude_projects: 빼고 볼 사업 (검증에서 정답 사업)"""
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
        if share < OPTION_SHARE or k < 2:
            continue
        text = _rep(Counter(c["names"]), orgs)
        if not text:
            continue
        pos = mean(p for s in c["names"] for p in positions[s])
        lv = Counter(v for s in c["names"] for v in levels[s]).most_common(1)[0][0]
        items.append({"text": text, "n": k, "share": round(share, 3), "common": share >= COMMON_SHARE,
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


def render(entry: dict, optional: bool = False, bullet: str = "○", sub_bullet: str = "-") -> str:
    """사전 항목 → 세부내용 글 (공통 항목, optional 이면 선택 항목도)"""
    lines = []
    for it in entry["items"]:
        if it["common"] or optional:
            lines.append(f"  {sub_bullet} {it['text']}" if it["level"] else f"{bullet} {it['text']}")
    return "\n".join(lines)
