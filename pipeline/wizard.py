"""초안 만들기 마법사: 사업유형 → 기본정보 → 기준설정 → 초안 (조달청 RFP 자동생성과 같은 순서).

기준설정에서 고른 분류(보안·연계 등)마다, 같은 분야·같은 사업유형 사업들에 많이 나오는 요구사항을 보여 주고,
고른 요구사항으로 초안을 한 번에 만든다. 세부내용은 그 요구사항이 실린 실제 제안요청서의 세부내용을
초안의 문체 기준에 맞춰 가져온다 (매핑. AI 를 쓰지 않으므로 빠르고, 출처가 남음).
"""
import hashlib
import math
import re

from django.db import transaction

from . import drafting, gaps, style
from .models import Assist, Draft, DraftItem, ReqCategory, Requirement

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
PRESELECT_SHARE = 0.25  # 이 비율 이상이면 처음부터 체크
PRESELECT_MIN = {"SFR": 10}  # 비율이 낮아도 분류마다 위에서 이만큼은 체크 (나머지 분류는 3)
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


def candidates(system: str, biz_type: str, cats: list[str], keywords: list[str], exclude=()) -> dict:
    """고른 분류의 요구사항 후보. groups: [(코드, 분류 이름, [후보...])], 후보에는 share·checked·matched 가 붙음.
    missing: 후보 중 어디에도 없는 '꼭 넣을 기능' (새 요구사항으로 만듦). exclude: 비교에서 뺄 사업 pk (eval_wizard)"""
    res = gaps.common([system], biz_type, min_biz=MIN_BIZ_POOL, exclude=exclude)
    pool_n = max(res["pool_n"], 1)
    floor = max(gaps.MIN_SUPPORT, math.ceil(pool_n * MIN_SHARE))
    wanted = ["SFR", *[c for c in cats if c != "SFR"]]
    kw_norm = [(k, gaps.normalize(k)) for k in keywords]
    matched_kw = set()
    by_cat = {c: [] for c in wanted}
    for it in res["items"]:
        # 묶음 대표(key)는 묶음의 첫 명칭이라 화면 이름(name)과 다를 수 있음 → 둘 다 봄
        if it["category"] not in by_cat or is_vague(it["key"]) or is_vague(it["name"]):
            continue
        hit = [k for k, n in kw_norm if n and n in it["key"]]
        if it["n_projects"] < floor and not hit:
            continue
        matched_kw.update(hit)
        by_cat[it["category"]].append({**it, "share": it["n_projects"] / pool_n, "matched": hit})
    groups = []
    labels = dict(ReqCategory.choices)
    for c in wanted:
        rows = sorted(by_cat[c], key=lambda r: (not r["matched"], -r["n_projects"], r["name"]))
        rows = rows[:CAP.get(c, CAP_OTHER)]
        top = PRESELECT_MIN.get(c, 3)
        show = SHOW.get(c, SHOW_OTHER)
        for i, r in enumerate(rows):
            r["more"] = i >= show and not r["matched"]
            r["checked"] = bool(r["matched"]) or (not r["more"] and (r["share"] >= PRESELECT_SHARE or i < top))
        groups.append((c, labels[c], rows))
    return {**res, "groups": groups, "floor": floor,
            "missing": [k for k, _ in kw_norm if k not in matched_kw]}


def _clean_name(name: str) -> str:
    return gaps._LEAD_NO.sub("", name or "").strip()[:200]


@transaction.atomic
def create_draft(owner, info: dict, picked: list[dict], extra_names: list[str]) -> Draft:
    """고른 후보(candidates 의 행)와 새로 만들 이름으로 초안을 만든다.
    info: title·system·biz_type·style_ref·meta. 번호는 분류마다 1부터 (빈 초안이라 겹치지 않음)"""
    draft = Draft.objects.create(owner=owner, title=info["title"], system=info["system"], biz_type=info["biz_type"],
                                 style_ref=info.get("style_ref", ""), meta=info.get("meta", {}),
                                 memo=info.get("memo", ""), template=info.get("template"),
                                 sections=info.get("sections") or [], old_names=info.get("old_names") or [])
    profile = style.get(draft.style_ref)
    details = dict(Requirement.objects.filter(pk__in=[p["rid"] for p in picked if p.get("rid")])
                   .values_list("pk", "detail"))
    seqs, items = {}, []

    def add(category, name, detail, assist):
        seqs[category] = seqs.get(category, 0) + 1
        it = DraftItem(draft=draft, category=category, seq=seqs[category], name=name, detail=detail,
                       assist=assist if detail.strip() else "", last_editor=owner)
        it.definition = drafting.default_definition(it, profile)
        it.output = profile.outputs.get(category) or drafting.DEFAULT_OUTPUT.get(category, "")
        items.append(it)

    for p in picked:
        raw = details.get(p.get("rid"), "")
        blocks = drafting.detail_blocks(raw, profile)[:drafting.AUTO_ITEMS] if raw else []
        add(p["category"], _clean_name(p["name"]), "\n".join(blocks), Assist.SIMILAR)
    for name in extra_names:
        # 목록에 없던 기능: 한 건씩 비슷한 요구사항을 찾아 채움 (최대 MAX_KEYWORDS 건이라 몇 초 안)
        fill = drafting.autofill("SFR", name[:200], profile=profile)
        add("SFR", name[:200], fill["detail"], Assist.SIMILAR if fill["source"]["kind"] == "similar" else "")
    DraftItem.objects.bulk_create(items)
    return draft
