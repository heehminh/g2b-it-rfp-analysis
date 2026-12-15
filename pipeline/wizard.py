"""초안 만들기 마법사: 사업유형 → 기본정보 → 기준설정 → 초안 (조달청 RFP 자동생성과 같은 순서).

기준설정에서 고른 분류(보안·연계 등)마다, 같은 분야·같은 사업유형 사업들에 많이 나오는 요구사항을 보여 주고,
고른 요구사항으로 초안을 한 번에 만든다. 세부내용은 그 요구사항이 실린 실제 제안요청서의 세부내용을
초안의 문체 기준에 맞춰 가져온다 (매핑. AI 를 쓰지 않으므로 빠르고, 출처가 남음).
"""
import hashlib
import math
import re

from django.db import transaction

from . import coverage, drafting, gaps, reqparams, skeleton, stdreq, style
from .models import Assist, Draft, DraftItem, ReqCategory, Requirement, StdRequirement

BIZ_TYPES = ("신규 구축", "고도화", "유지보수·운영", "ISP·컨설팅")

# 기준설정: 분류마다 무엇을 넣는지. 기능 요구사항(SFR)은 항상 넣음
CRITERIA = [
    ("SER", "보안", "접근 통제, 개인정보 보호, 보안 점검"),
    ("SIR", "외부 시스템 연계", "그룹웨어·SSO·타 기관 시스템과 주고받기"),
    ("DAR", "데이터 이관·정비", "기존 데이터 옮기기, 데이터 표준"),
    ("PER", "성능", "응답 시간, 동시 사용자"),
    ("TER", "테스트", "단위·통합 테스트, 결과 보고"),
    ("QUR", "품질", "웹 접근성, 호환성, 사용성"),
    ("COR", "제약사항", "준수할 법령·표준·기술 제약"),
    ("ECR", "장비·SW 도입", "서버·DBMS·상용 SW 구매"),
    ("PMR", "프로젝트 관리", "일정·인력·위험 관리, 보고"),
    ("PSR", "프로젝트 지원", "교육, 기술 지원, 하자 보수"),
    ("SAR", "안전", "작업 안전, 재해 대비"),
]
# 사업유형마다 처음부터 고르는 분류: 그 사업유형 제안요청서의 절반 이상에 그 분류 요구사항이 있음 (2026-12-11, 398개 사업).
# 유지보수·운영: 제약사항 97% → 넣고 성능 17% → 뺌. ISP·컨설팅: 보안 100%·데이터 64%·품질 55% → 넣음. 고도화: 장비·SW 54% → 넣음
DEFAULT_CATS = {
    "신규 구축": ["SER", "SIR", "DAR", "PER", "TER", "QUR", "COR", "ECR", "PMR", "PSR"],
    "고도화": ["SER", "SIR", "DAR", "PER", "TER", "QUR", "COR", "ECR", "PMR", "PSR"],
    "유지보수·운영": ["SER", "QUR", "COR", "PMR", "PSR"],
    "ISP·컨설팅": ["SER", "DAR", "QUR", "COR", "PMR", "PSR"],
}

CAP = {"SFR": 60}       # 분류별 후보 최대 개수 (나머지 분류는 CAP_OTHER). 바로 보이는 건 SHOW 만큼, 나머지는 '더 보기'
CAP_OTHER = 20
SHOW = {"SFR": 40}      # 처음 보이는 개수 (나머지 분류는 SHOW_OTHER). 체크는 이 안에서만
SHOW_OTHER = 12
MIN_SHARE = 0.05        # 비교 사업의 이 비율 이상에 나와야 목록에 (사업이 많을 때 두 곳짜리가 넘치지 않게)
# 처음 체크: (비교 사업 중 비율 + 사업명이 가장 비슷한 NEAR_K 곳 중 비율) / 2 가 PRESELECT_SCORE 이상.
# 사업명에 특징 낱말이 없으면('2027년 ERP 고도화 사업') 비교 사업 비율만 봄. 2026-12-11 eval_wizard 로 정함:
# 예전(비율 0.25 이상 + 분류마다 위에서 N 개는 무조건) 체크 정밀도 33~40% → 41~50%. 위에서 N 개 무조건 체크는 23~26% 라 뺌
PRESELECT_SCORE = 0.30
# 고른 분류(기능 빼고)에 처음 체크가 하나도 없으면 점수 높은 순으로 이만큼은 체크 (2026-12-14: 연계·성능을 골랐는데
# 최고 점수가 0.296·0.22 라 0건으로 초안이 만들어진 일). 분류를 고른 것 자체가 그 분류가 필요하다는 뜻이므로
MIN_PICK = 2
NEAR_K = 10
# 사업명 비교에서 빼는 흔한 낱말 (사업 성격이 아니라 어느 사업에나 붙는 말)
_GENERIC = re.compile(r"20\d\d|\d+차|년도?|사업|용역|구축|고도화|개발|시스템|정보|유지보수|유지관리|운영|통합|및|위탁|긴급|재공고|"
                      r"기능|개선|도입|차세대|신규|컨설팅|ISP|ISMP|수립|전환|구매|설치|"
                      r"ERP|erp|그룹웨어|업무포털|포털|경영지원|전사적|자원관리")   # 분야 이름: 같은 분야 사업이면 다 붙음


def title_grams(name: str) -> set:
    """사업명의 특징 글자 두 개씩 (괄호 안·흔한 낱말·숫자 연도를 뺌)"""
    s = _GENERIC.sub(" ", re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", name or ""))
    s = re.sub(r"[^0-9A-Za-z가-힣]", "", s).lower()
    return {s[i:i + 2] for i in range(len(s) - 1)}


def near_projects(title: str, pool_names: dict) -> list:
    """비교 사업 중 사업명이 가장 비슷한 NEAR_K 곳의 pk. 사업명에 특징 낱말이 없거나 비슷한 곳이 하나도 없으면 []"""
    mine = title_grams(title)
    if len(mine) < 2:
        return []
    sims = {pk: len(mine & g) / len(mine | g) for pk, name in pool_names.items() if (g := title_grams(name))}
    if not any(sims.values()) or len(pool_names) <= NEAR_K:
        return []
    return sorted(sims, key=lambda pk: (-sims[pk], pk))[:NEAR_K]
MAX_KEYWORDS = 5        # '꼭 넣을 기능'으로 새로 만드는 요구사항 수
MIN_BIZ_POOL = 10       # 같은 분야·같은 사업유형 사업이 이보다 적으면 분야만 같은 사업과 비교 (몇 곳뿐이면 우연이 섞임)
# 이름만으로는 무엇인지 모르는 요구사항 (세부내용이 사업마다 제각각이라 초안에 그대로 넣기 어려움)
VAGUE_NAMES = {"일반사항", "기타사항", "공통사항", "기타", "일반", "공통", "기타요구사항", "일반요구사항"}
_VAGUE = re.compile(r"^(?:공통|일반|기타)+(?:사항|요구사항|요구|요건)?$")


def is_vague(name: str) -> bool:
    """'공통사항'·'일반 요구사항'·'기타' 처럼 이름만으로는 무엇인지 모르는 요구사항 (정규화해서 봄)"""
    n = gaps.normalize(name)
    return n in VAGUE_NAMES or bool(_VAGUE.match(n))


def keywords_of(text: str) -> list[str]:
    seen = []
    for k in (text or "").replace("\n", ",").split(","):
        k = k.strip()[:60]
        if k and k not in seen:
            seen.append(k)
    return seen[:MAX_KEYWORDS]


def signature(*parts) -> str:
    """기준이 바뀌었는지 알아보는 값 (바뀌면 체크를 처음 상태로 되돌림)"""
    return hashlib.sha1(repr(parts).encode()).hexdigest()[:12]


def candidates(system: str, biz_type: str, cats: list[str], keywords: list[str], exclude=(), title: str = "") -> dict:
    """고른 분류의 요구사항 후보. groups: [(코드, 분류 이름, [후보...])], 후보에는 share·near·checked·matched 가 붙음.
    missing: 후보 중 어디에도 없는 '꼭 넣을 기능' (새 요구사항으로 만듦). exclude: 비교에서 뺄 사업 pk (eval_wizard).
    title: 새 사업명 — 이름이 비슷한 비교 사업에 있는 요구사항을 처음 체크할 때 더 봄"""
    res = gaps.common([system], biz_type, min_biz=MIN_BIZ_POOL, exclude=exclude)
    near = near_projects(title, res["pool_names"])
    pool_n = max(res["pool_n"], 1)
    floor = max(gaps.MIN_SUPPORT, math.ceil(pool_n * MIN_SHARE))
    wanted = ["SFR", *[c for c in cats if c != "SFR"]]
    kw_norm = [(k, gaps.normalize(k)) for k in keywords]
    matched_kw = set()
    by_cat = {c: [] for c in wanted}
    pool = [it for it in res["items"]
            # 묶음 대표(key)는 묶음의 첫 명칭이라 화면 이름(name)과 다를 수 있음 → 둘 다 봄
            if it["category"] in by_cat and not is_vague(it["key"]) and not is_vague(it["name"])]
    # '꼭 넣을 기능' 하나는 가장 잘 맞는 후보 하나에만 (짧은 말 '계약'이 '위탁계약관리'까지 모두 체크하지 않게, 2026-12-14):
    # 명칭이 그 말로 시작 → 명칭이 짧음 → 사업 많음 순
    best = {}
    for k, n in kw_norm:
        # 화면 이름으로만 찾음: 묶음 대표(key)가 화면 이름과 전혀 다른 묶음이 있음 ('수주자재재고…' 묶음의 이름이 '대출 관리')
        hits = [it for it in pool if n and n in gaps.normalize(it["name"])]
        if hits:
            best[k] = min(hits, key=lambda it: (not gaps.normalize(it["name"]).startswith(n), len(it["name"]),
                                                -it["n_projects"]))["key"]
    for it in pool:
        hit = [k for k, _ in kw_norm if best.get(k) == it["key"]]
        if it["n_projects"] < floor and not hit:
            continue
        matched_kw.update(hit)
        share = it["n_projects"] / pool_n
        n_near = sum(pk in it["pids"] for pk in near)
        score = (share + n_near / len(near)) / 2 if near else share
        by_cat[it["category"]].append({**it, "share": share, "near": n_near, "score": score, "matched": hit})
    groups = []
    labels = dict(ReqCategory.choices)
    for c in wanted:
        rows = sorted(by_cat[c], key=lambda r: (not r["matched"], -r["n_projects"], r["name"]))
        rows = rows[:CAP.get(c, CAP_OTHER)]
        show = SHOW.get(c, SHOW_OTHER)
        for i, r in enumerate(rows):
            r["more"] = i >= show and not r["matched"]
            r["checked"] = bool(r["matched"]) or (not r["more"] and r["score"] >= PRESELECT_SCORE)
        if c != "SFR" and not any(r["checked"] for r in rows):
            for r in sorted(rows, key=lambda r: -r["score"])[:MIN_PICK]:
                r["checked"] = r["min_pick"] = True
                r["more"] = False
        groups.append((c, labels[c], rows))
    stdreq.attach([r for _, _, rows in groups for r in rows], system)
    stdreq.rename_rows([r for _, _, rows in groups for r in rows])
    new_skeleton = skeleton.apply_to_candidates(biz_type, groups, wanted)
    return {**res, "groups": groups, "floor": floor, "near_n": len(near), "skeleton": new_skeleton,
            "missing": [k for k, _ in kw_norm if k not in matched_kw]}


def scope_keywords(res: dict, meta: dict) -> list[str]:
    """사업 범위·목표 조각 중 처음 체크된 후보 명칭에 없는 기능 → '꼭 넣을 기능' 후보 (4단계를 처음 열 때 미리 넣음).
    연계 줄(연계 요구사항에서 다룸)과 이관·교육·보안·성능·인프라 조각(필수 골격·다른 분류에서 다룸)은 뺌.
    짧은 말('인사')이 이미 체크된 후보('인사정보 관리')에 있으면 넣지 않음 — 넣으면 그 말이 든 후보가 모두 체크되므로"""
    names = "\n".join(r["name"] for _, _, rows in res["groups"] for r in rows if r["checked"])
    out = []
    for key in ("scope", "goal"):
        for line in (meta.get(key) or "").splitlines():
            # 줄 전체가 다른 분류의 일이면 건너뜀 ('데이터 이관 및 검증'의 '검증', '교육 및 안정화 지원')
            if coverage.LINK.search(line) or coverage._category("", [line]) != "SFR":
                continue
            for toks in coverage._chunks(line):
                kw = " ".join(toks)
                if kw in out or coverage._category("", toks) != "SFR":
                    continue
                if any(not coverage._found(t, names) for t in toks):
                    out.append(kw)
    return out


def _clean_name(name: str) -> str:
    return gaps._LEAD_NO.sub("", name or "").strip()[:200]


@transaction.atomic
def create_draft(owner, info: dict, picked: list[dict], extra_names: list[str], trend=(), skeleton_keys=(),
                 params=None) -> Draft:
    """고른 후보(candidates 의 행)와 새로 만들 이름으로 초안을 만든다.
    info: title·system·biz_type·style_ref·meta. 번호는 분류마다 1부터 (빈 초안이라 겹치지 않음).
    세부내용: 표준 요구사항 사전(stdreq)에 있으면 여러 기관 공통 항목, 없으면 그 묶음의 실제 요구사항 한 건에서 가져옴
    (다른 기관들과 가장 많이 겹치는 것, stdreq.representative).
    trend: 마법사 '최근 늘어나는 요구사항'에서 고른 사전 항목 pk (동향 요구사항은 모든 항목이 선택이라 많은 순으로 넣음)
    skeleton_keys: 후보에 없어 기본 문구로 새로 넣을 필수 골격 주제 (skeleton.TOPICS 키)
    params: 성능·보안 고르기 칸에서 정한 값 (reqparams). meta["params"] 에 남기고, 값을 정한 주제는 골격 문구로 꼭 넣음"""
    params = dict(params or {})
    if params:
        info = {**info, "meta": {**info.get("meta", {}), "params": params}}
    force = reqparams.topics_of(params)
    draft = Draft.objects.create(owner=owner, title=info["title"], system=info["system"], biz_type=info["biz_type"],
                                 style_ref=info.get("style_ref", ""), meta=info.get("meta", {}),
                                 memo=info.get("memo", ""), template=info.get("template"),
                                 sections=info.get("sections") or [], old_names=info.get("old_names") or [])
    profile = style.get(draft.style_ref)
    std = StdRequirement.objects.in_bulk([p["std"] for p in picked if p.get("std")] + list(trend))
    seqs, items = {}, []

    def add(category, name, detail, assist, entry=None, output="", definition=""):
        seqs[category] = seqs.get(category, 0) + 1
        it = DraftItem(draft=draft, category=category, seq=seqs[category], name=name, detail=detail,
                       assist=assist if detail.strip() else "", last_editor=owner)
        it.definition = (definition or (stdreq.useful_definition(entry) if entry else "")
                         or drafting.default_definition(it, profile))
        it.output = (output or profile.outputs.get(category) or (", ".join(entry.outputs[:3]) if entry else "")
                     or drafting.DEFAULT_OUTPUT.get(category, ""))
        items.append(it)

    def from_std(entry, optional=False):
        blocks = stdreq.blocks(entry, profile)
        if optional or not blocks:   # 공통 항목이 없으면(동향 요구사항) 선택 항목을 많은 순으로
            blocks += stdreq.blocks(entry, profile, optional=True)
        return "\n".join(blocks[:drafting.AUTO_ITEMS])

    def from_one(row) -> str:
        """비슷한 요구사항 한 건의 세부내용 (고를 근거가 없으면 rid)"""
        render = lambda d: "\n".join(drafting.detail_blocks(d, profile)[:drafting.AUTO_ITEMS])   # noqa: E731
        rid = stdreq.representative(row.get("members", ()), render) or row.get("rid")
        raw = Requirement.objects.filter(pk=rid).values_list("detail", flat=True).first() if rid else ""
        return render(raw) if raw else ""

    for p in picked:
        entry = std.get(p.get("std"))
        if entry and (detail := from_std(entry)):
            add(p["category"], _clean_name(p["name"]), detail, Assist.STD, entry)
            continue
        add(p["category"], _clean_name(p["name"]), from_one(p), Assist.SIMILAR)
    index = None
    for name in extra_names:
        # 목록에 없던 기능: 사전에서 이름으로 찾고, 없으면 한 건씩 비슷한 요구사항을 찾아 채움 (최대 MAX_KEYWORDS 건이라 몇 초 안)
        index = index or stdreq.Index(draft.system)
        entry = index.find(name, "SFR")
        # 사전 명칭에 그 말이 통째로 있을 때만 ('관리회계'가 '일반회계-기준정보'로 잡히지 않게, 2026-12-14)
        if entry and gaps.normalize(name) not in gaps.normalize(entry.name):
            entry = None
        if entry and (detail := from_std(entry)):
            add("SFR", name[:200], detail, Assist.STD, entry)
            continue
        fill = drafting.autofill("SFR", name[:200], profile=profile)
        add("SFR", name[:200], fill["detail"], Assist.SIMILAR if fill["source"]["kind"] == "similar" else "")
    taken = {gaps.normalize(it.name) for it in items}
    for pk in trend:
        entry = std.get(pk)
        if entry and gaps.normalize(entry.name) not in taken:
            add(entry.category, entry.name[:200], from_std(entry, optional=True), Assist.STD, entry)
    # 이미 들어간 요구사항의 세부내용에 그 주제가 있으면 넣지 않음 (필수 골격 문구끼리는 보지 않음: 응답시간 문구의 '동시 사용자 수')
    before = list(items)
    for key in dict.fromkeys([*skeleton_keys, *sorted(force)]):
        t = skeleton.TOPICS.get(key)
        if t and (key in force or not any(it.category in t.search_cats() and t.matches(f"{it.name} {it.detail}")
                                          for it in before)):
            add(t.category, t.name, skeleton.detail(t, profile, params), Assist.SKELETON, output=t.output,
                definition=t.definition)
    DraftItem.objects.bulk_create(items)
    return draft
