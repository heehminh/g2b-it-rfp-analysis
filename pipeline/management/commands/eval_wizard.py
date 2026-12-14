"""초안 마법사 검증: 실제 제안요청서를 정답으로 떼어 두고, 마법사가 고르는 요구사항과 비교한다.

    python manage.py eval_wizard                      # 30개 사업 (분야·사업유형마다 고르게, 시드 1)
    python manage.py eval_wizard --n 60 --seed 2
    python manage.py eval_wizard --field ERP --biz-type 고도화
    python manage.py eval_wizard --keep-same-org      # 같은 기관의 다른 사업(작년 사업 등)도 비교 대상에 남김
    python manage.py eval_wizard --detail             # 세부내용도 비교: 지금(제안요청서 한 건) vs 표준 요구사항 사전(stdreq)
    python manage.py eval_wizard --draft              # 마법사가 실제로 만드는 초안의 세부내용을 정답과 비교

하는 일 (사업 하나마다)
1. 그 사업과, 같은 문서를 가진 사업, 같은 기관의 사업(기본)을 비교 대상에서 뺀다 (정답이 새어 들지 않게)
2. 마법사와 같은 입력(분야·사업유형·사업유형 기본 분류, '꼭 넣을 기능' 없음)으로 wizard.candidates 를 부른다
   추진 배경·사업 목표는 지금 마법사가 후보 고르기에 쓰지 않으므로 넣지 않는다
3. 정답(그 사업의 실제 요구사항 명칭)과 명칭 유사도(gaps.similarity >= gaps.HAVE)로 맞춰 본다
   - 체크: 마법사가 처음부터 체크한 것 → 정밀도(체크한 것 중 정답에 있는 비율), 재현율(정답 중 체크된 비율)
   - 목록: 화면에 보여 준 것 전체 → 재현율 (사용자가 다 골라도 닿을 수 있는 한계)
   - 비교 사업: 비교 사업 두 곳 이상에 있는 요구사항 전체 → 재현율. 여기에도 없으면 그 기관에만 있는 요구사항
결과: 화면 요약 + 05_산출물/검증/ 아래 CSV 세 개 (사업별, 놓친 요구사항, 정답에 드문 체크 요구사항)
초안(Draft)은 남기지 않는다.

--detail: 정답 요구사항 중 마법사 목록과 사전(분야 전체, 정답 사업·같은 기관은 빼고 그때그때 만듦) 둘 다에 있는 것마다,
정답 세부 항목(stdreq.split_items)과 아래 둘을 항목 단위로 맞춰 봄 (명칭 묶기와 같은 유사도 gaps.SAME 이상이면 같은 항목)
  - 지금: 마법사가 넣는 것 = 비슷한 요구사항 한 건의 세부내용 (drafting.detail_blocks 앞 AUTO_ITEMS 묶음)
  - 사전 공통 / 사전 공통+선택: stdreq.build_entry
항목 정밀도(넣은 항목 중 정답에 있는 것), 항목 재현율(정답 항목 중 넣은 것), 넣은 항목 수, 다른 기관 이름이 든 항목, 표 찌꺼기('│')

--draft: 마법사가 처음 체크한 후보 그대로 wizard.create_draft 를 불러 초안을 만들고(트랜잭션을 되돌려 남기지 않음), 초안 요구사항 중
정답과 명칭이 맞는 것의 세부내용을 항목 단위로 비교. 아래 넷을 같은 요구사항끼리 비교
  - 실제 초안: 저장된 사전 그대로 (사용자가 받는 것). 사전이 정답 사업까지 넣고 만든 것이라 점수가 높게 나옴
  - 정답 빼고 만든 사전: 같은 사전 항목을 정답 사업·같은 기관을 빼고 다시 만들어 넣음 (공정한 값)
  - 전체로 만든 자동 사전: 'Claude 정리' 글의 효과만 보려고, 정답을 빼지 않고 자동으로 다시 만든 것
  - 사전 없이 (한 건): 모든 요구사항을 사전이 없는 것처럼 비슷한 요구사항 한 건에서 채운 것 (고르는 방법은 stdreq.representative)
"""
import csv
import random
import re
import time
from collections import Counter, defaultdict

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from pipeline import drafting, gaps, stdreq, style, wizard
from pipeline.classify.rules import DRAFT_FIELDS
from pipeline.models import Assist, Document, Project, Requirement, StdRequirement

LEVELS = ("checked", "visible", "shown", "pool")
LEVEL_NAME = {"checked": "체크", "visible": "보이는 목록", "shown": "목록(더 보기 포함)", "pool": "비교 사업"}
# 비교 사업에는 있는데 목록에 안 나온 까닭 (고칠 곳이 다름)
WHY = {"category": "분류: 사업유형 기본 분류에 없는 분류 (DEFAULT_CATS)",
       "floor": "하한: 비교 사업 수가 floor 미만 (MIN_SHARE)",
       "cap": "상한: 분류별 목록 개수에서 잘림 (CAP·CAP_OTHER)",
       "vague": "이름: 뜻 없는 이름으로 뺌 (VAGUE_NAMES)"}


def truth_of(project) -> list[dict]:
    """정답: 사업의 요구사항 명칭 (정규화해서 같은 것은 하나, 뜻 없는 이름·빈 이름은 뺌)"""
    seen = {}
    for r in Requirement.objects.filter(project=project).exclude(name="").order_by("seq", "pk"):
        key = gaps.normalize(r.name)
        if len(key) < 2 or key in seen or wizard.is_vague(key):
            continue
        seen[key] = {"key": key, "name": r.name.strip()[:200], "category": gaps.category_of(r), "detail": r.detail}
    return list(seen.values())


def draft_field(project) -> str:
    return next((f for f in project.fields or [] if f in DRAFT_FIELDS), "")


def eligible(field="", biz_type="") -> list:
    out = []
    for p in Project.objects.filter(requirements__isnull=False).distinct().order_by("pk"):
        f = draft_field(p)
        if not f or p.biz_type not in wizard.BIZ_TYPES:
            continue
        if (field and f != field) or (biz_type and p.biz_type != biz_type):
            continue
        out.append(p)
    # 요구사항 수는 정답을 만들어 봐야 알므로 고른 뒤에 거름 (파싱이 덜 된 사업은 정답으로 쓰지 않음)
    return out


def sample(projects, n, seed, min_reqs) -> list:
    """(분야, 사업유형)마다 돌아가며 하나씩 뽑음. 정답 요구사항이 min_reqs 개 미만이면 건너뜀"""
    rng = random.Random(seed)
    groups = defaultdict(list)
    for p in projects:
        groups[(draft_field(p), p.biz_type)].append(p)
    for g in groups.values():
        rng.shuffle(g)
    order = sorted(groups)
    picked = []
    while len(picked) < n and any(groups.values()):
        for k in order:
            while groups[k]:
                p = groups[k].pop()
                t = truth_of(p)
                if len(t) >= min_reqs:
                    picked.append((p, t))
                    break
            if len(picked) >= n:
                break
    return picked


def excluded(project, keep_same_org=False) -> set:
    """비교에서 뺄 사업: 자기 자신, 같은 문서(사본)를 가진 사업, 같은 기관의 사업"""
    out = {project.pk}
    docs = Document.objects.filter(notice__project=project)
    ids = set(docs.values_list("pk", flat=True)) | set(docs.exclude(duplicate_of=None).values_list("duplicate_of", flat=True))
    out |= set(Document.objects.filter(Q(pk__in=ids) | Q(duplicate_of__in=ids))
               .exclude(notice__project=None).values_list("notice__project", flat=True))
    org = (project.demand_org or project.org).strip()
    if org and not keep_same_org:
        out |= set(Project.objects.filter(Q(demand_org=org) | Q(demand_org="", org=org)).values_list("pk", flat=True))
    return out


THRESHOLD = gaps.HAVE   # 명칭 유사도가 이 이상이면 같은 요구사항 (--threshold)


def matches(key: str, keys) -> bool:
    return any(gaps.similarity(key, k) >= THRESHOLD for k in keys)


def evaluate(project, truth, keep_same_org=False) -> dict:
    field = draft_field(project)
    cats = wizard.DEFAULT_CATS[project.biz_type]
    ex = excluded(project, keep_same_org)
    res = wizard.candidates(field, project.biz_type, cats, [], exclude=ex, title=project.name)
    shown = [r for _, _, rows in res["groups"] for r in rows]
    sets = {"checked": [r for r in shown if r["checked"]], "visible": [r for r in shown if not r["more"]],
            "shown": shown, "pool": res["items"]}
    keys = {lv: [r["key"] for r in rows] for lv, rows in sets.items()}
    tkeys = [t["key"] for t in truth]
    wanted = {"SFR", *cats}
    for t in truth:
        t["hit"] = {lv: matches(t["key"], keys[lv]) for lv in LEVELS}
        t["why"] = ""
        if t["hit"]["pool"] and not t["hit"]["shown"]:
            near = [r for r in res["items"] if gaps.similarity(t["key"], r["key"]) >= THRESHOLD]
            if all(r["category"] not in wanted for r in near):
                t["why"] = "category"
            elif all(wizard.is_vague(r["key"]) or wizard.is_vague(r["name"]) for r in near if r["category"] in wanted):
                t["why"] = "vague"
            elif all(r["n_projects"] < res["floor"] for r in near if r["category"] in wanted):
                t["why"] = "floor"
            else:
                t["why"] = "cap"
    checked = [{"key": r["key"], "name": r["name"], "category": r["category"], "share": r["share"],
                "in_truth": matches(r["key"], tkeys)} for r in sets["checked"]]
    return {"project": project, "field": field, "scope": res["scope"], "pool_n": res["pool_n"], "ex": ex, "shown": shown,
            "excluded": len(ex), "truth": truth, "checked": checked, "n_shown": len(shown), "n_pool": len(res["items"])}


DETAIL_WAYS = ("지금(한 건)", "사전 공통", "사전 공통+선택")


def item_sim(a: str, b: str, strict: bool = False) -> float:
    """항목 유사도. strict: 짧은 항목이 긴 항목의 절반보다 짧으면 '포함'으로 높게 치지 않음
    ('출퇴근 관리' 같은 짧은 항목이 그 말이 든 긴 문장과 다 맞는 것을 막음)"""
    if strict and min(len(a), len(b)) < max(len(a), len(b)) / 2:
        ga, gb = gaps._bigrams(a), gaps._bigrams(b)
        return len(ga & gb) / len(ga | gb) if ga and gb else 0.0
    return gaps.similarity(a, b)


def _item_keys(text: str) -> list[str]:
    return [k for k in dict.fromkeys(gaps.normalize(t) for t, _ in stdreq.split_items(text)) if len(k) >= 4]


def _best(key, rows):
    best = max(rows, key=lambda r: gaps.similarity(key, r["key"]), default=None)
    return best if best and gaps.similarity(key, best["key"]) >= THRESHOLD else None


def evaluate_detail(r: dict, org_re, org_names=()) -> list[dict]:
    """세부내용 비교 (--detail). r = evaluate 결과. 정답 요구사항마다 방법별 {n, hit, covered, truth_n, org, table}
    (hit_s·covered_s 는 strict 유사도). 마지막에 {"cover": (마법사가 채울 수 있는 수, 그중 사전에도 있는 수)}"""
    lib = gaps.common([r["field"]], "", min_biz=gaps.MIN_POOL, exclude=r["ex"])["items"]
    def one(row):   # 마법사가 한 건에서 가져오는 글 (wizard.create_draft 와 같음)
        render = lambda d: "\n".join(drafting.detail_blocks(d, style.DEFAULT)[:drafting.AUTO_ITEMS])   # noqa: E731
        rid = stdreq.representative(row.get("members", ()), render) or row.get("rid")
        raw = Requirement.objects.filter(pk=rid).values_list("detail", flat=True).first() if rid else ""
        return render(raw) if raw else ""

    out, fillable, in_lib = [], 0, 0
    for t in r["truth"]:
        tkeys = _item_keys(t["detail"])
        cand = _best(t["key"], r["shown"])
        if len(tkeys) < 2 or not cand or not (single := one(cand)):
            continue
        fillable += 1
        entry_row = _best(t["key"], lib)
        entry = stdreq.build_entry(entry_row["members"], org_names, exclude_projects=r["ex"]) if entry_row else None
        if not entry or not any(x["common"] for x in entry["items"]):
            continue
        in_lib += 1
        texts = {DETAIL_WAYS[0]: single, DETAIL_WAYS[1]: stdreq.render(entry),
                 DETAIL_WAYS[2]: stdreq.render(entry, optional=True)}
        row = {"category": t["category"]}
        for way, text in texts.items():
            gkeys = _item_keys(text)
            row[way] = {"n": len(gkeys), "chars": sum(map(len, gkeys)),
                        "hit": sum(any(gaps.similarity(g, k) >= gaps.SAME for k in tkeys) for g in gkeys),
                        "covered": sum(any(gaps.similarity(k, g) >= gaps.SAME for g in gkeys) for k in tkeys),
                        "hit_s": sum(any(item_sim(g, k, True) >= gaps.SAME for k in tkeys) for g in gkeys),
                        "covered_s": sum(any(item_sim(k, g, True) >= gaps.SAME for g in gkeys) for k in tkeys),
                        "truth_n": len(tkeys), "org": sum(bool(org_re and org_re.search(x)) for x in text.splitlines()),
                        "table": text.count("│")}
        out.append(row)
    out.append({"cover": (fillable, in_lib)})
    return out


DRAFT_WAYS = ("실제 초안", "정답 빼고 만든 사전", "사전 없이 (한 건)", "전체로 만든 자동 사전")
_RAIL = re.compile("철도공사|코레일")   # 'Claude 정리' 글은 철도공사 제안요청서 문장을 바탕으로 함


def _rebuild_std(picked, members, org_names, exclude) -> list[dict]:
    """고른 후보의 사전 항목을 요구사항에서 다시 만들어 DB에 덮어씀 (부른 쪽 트랜잭션에서 되돌림).
    exclude 로 빼고 나면 만들 수 없는 것(기관 부족·공통 항목 없음)은 사전이 없는 후보가 됨 (build_std_reqs 와 같은 기준)"""
    objs = StdRequirement.objects.in_bulk([p["std"] for p in picked if p.get("std")])
    ok = set()
    for pk, obj in objs.items():
        e = stdreq.build_entry(members.get((obj.field, obj.key), ()), org_names, exclude_projects=exclude)
        if e and any(x["common"] for x in e["items"]):
            StdRequirement.objects.filter(pk=pk).update(items=e["items"], outputs=e["outputs"],
                                                        definition=e["definition"][:500])
            ok.add(pk)
    return [{**p, "std": p.get("std") if p.get("std") in ok else None} for p in picked]


def wizard_draft(project, picked) -> list[tuple]:
    """마법사가 만드는 그대로의 초안 → picked 차례대로 [(세부내용, 출처)]. 트랜잭션은 부른 쪽에서 되돌림"""
    owner, _ = get_user_model().objects.get_or_create(username="eval_wizard_tmp")
    info = {"title": project.name, "system": draft_field(project), "biz_type": project.biz_type}
    draft = wizard.create_draft(owner, info, picked, [])
    made = {(it.category, it.seq): (it.detail, it.assist) for it in draft.items.all()}
    seqs, out = Counter(), []
    for p in picked:
        seqs[p["category"]] += 1
        out.append(made[p["category"], seqs[p["category"]]])
    return out


def _score(text, tkeys) -> dict:
    gkeys = _item_keys(text)
    return {"n": len(gkeys), "truth_n": len(tkeys),
            "hit": sum(any(gaps.similarity(g, k) >= gaps.SAME for k in tkeys) for g in gkeys),
            "covered": sum(any(gaps.similarity(k, g) >= gaps.SAME for g in gkeys) for k in tkeys),
            "hit_s": sum(any(item_sim(g, k, True) >= gaps.SAME for k in tkeys) for g in gkeys),
            "covered_s": sum(any(item_sim(k, g, True) >= gaps.SAME for g in gkeys) for k in tkeys)}


def evaluate_draft(r: dict, org_names, members) -> dict:
    """초안 그대로 비교 (--draft). r = evaluate 결과. {"items": 초안 요구사항 수, "matched": 정답에 명칭이 있는 것,
    "rows": [{status, assist, rail, 방법: 점수}]} (rows 는 정답 세부 항목이 2개 이상인 것)"""
    picked = [x for x in r["shown"] if x["checked"]]
    project = r["project"]
    status = dict(StdRequirement.objects.filter(pk__in=[p["std"] for p in picked if p.get("std")])
                  .values_list("pk", "status"))
    made = {}
    ways = (lambda: picked,
            lambda: _rebuild_std(picked, members, org_names, r["ex"]),
            lambda: [{**p, "std": None} for p in picked],
            lambda: _rebuild_std(picked, members, org_names, set()))
    for way, rows in zip(DRAFT_WAYS, ways):
        with transaction.atomic():
            made[way] = wizard_draft(project, rows())
            transaction.set_rollback(True)
    out, matched = [], 0
    rail = bool(_RAIL.search(project.demand_org or project.org))
    for i, p in enumerate(picked):
        t = _best(gaps.normalize(p["name"]), r["truth"])
        if not t:
            continue
        matched += 1
        tkeys = _item_keys(t["detail"])
        if len(tkeys) < 2:
            continue
        row = {"status": status.get(p.get("std"), ""), "assist": made[DRAFT_WAYS[0]][i][1], "rail": rail}
        for way in DRAFT_WAYS:
            row[way] = _score(made[way][i][0], tkeys)
            row[way]["assist"] = made[way][i][1]
        out.append(row)
    return {"items": len(picked), "matched": matched, "rows": out}


def ratio(a, b):
    return a / b if b else 0.0


class Command(BaseCommand):
    help = "초안 마법사 검증: 실제 제안요청서를 정답으로 떼어 두고 마법사가 고르는 요구사항과 비교"

    def add_arguments(self, parser):
        parser.add_argument("--n", type=int, default=30, help="검증할 사업 수 (기본 30)")
        parser.add_argument("--seed", type=int, default=1)
        parser.add_argument("--field", default="", help=f"분야 하나만: {', '.join(DRAFT_FIELDS)}")
        parser.add_argument("--biz-type", default="", help=f"사업유형 하나만: {', '.join(wizard.BIZ_TYPES)}")
        parser.add_argument("--min-reqs", type=int, default=10, help="정답 요구사항이 이보다 적은 사업은 뺌 (기본 10)")
        parser.add_argument("--keep-same-org", action="store_true", help="같은 기관의 다른 사업도 비교 대상에 남김")
        parser.add_argument("--top", type=int, default=20, help="놓친·군더더기 목록 개수 (기본 20)")
        parser.add_argument("--threshold", type=float, default=gaps.HAVE,
                            help=f"같은 요구사항으로 볼 명칭 유사도 (기본 {gaps.HAVE}. 0.5~0.6 은 절반쯤 다른 요구사항이 섞임 → 0.6 과 같이 보기)")
        parser.add_argument("--no-csv", action="store_true")
        parser.add_argument("--detail", action="store_true", help="세부내용도 비교 (지금 방식 vs 표준 요구사항 사전)")
        parser.add_argument("--draft", action="store_true", help="마법사가 실제로 만드는 초안의 세부내용을 정답과 비교")

    def handle(self, *args, **o):
        global THRESHOLD
        THRESHOLD = o["threshold"]
        pool = eligible(o["field"], o["biz_type"])
        picked = sample(pool, o["n"], o["seed"], o["min_reqs"])
        if not picked:
            self.stdout.write("검증할 사업이 없습니다 (분야·사업유형·요구사항 수 조건을 확인하세요).")
            return
        self.stdout.write(f"대상 사업 {len(pool)}개 중 {len(picked)}개 검증 (시드 {o['seed']}"
                          f"{', 같은 기관 사업 포함' if o['keep_same_org'] else ', 같은 기관 사업 제외'}, 유사도 {THRESHOLD})")
        results, t0 = [], time.monotonic()
        for i, (p, truth) in enumerate(picked, 1):
            r = evaluate(p, truth, o["keep_same_org"])
            results.append(r)
            hit = sum(t["hit"]["checked"] for t in truth)
            self.stdout.write(f"  [{i}/{len(picked)}] {p.name[:40]} ({r['field']}·{p.biz_type}, 비교 {r['pool_n']}곳 "
                              f"{r['scope']}) 정답 {len(truth)}개 중 체크로 {hit}개  {time.monotonic() - t0:.0f}초")
        self.summary(results, o["top"])
        if o["detail"]:
            self.detail_summary(results)
        if o["draft"]:
            self.draft_summary(results)
        if not o["no_csv"]:
            self.write_csv(results, o["top"])

    def summary(self, results, top):
        w = self.stdout.write
        truth = [t for r in results for t in r["truth"]]
        checked = [c for r in results for c in r["checked"]]
        w("")
        w(f"== 결과: 사업 {len(results)}개, 정답 요구사항 {len(truth)}개, 체크된 후보 {len(checked)}개 ==")
        prec = ratio(sum(c["in_truth"] for c in checked), len(checked))
        w(f"체크 정밀도 (체크한 것 중 실제 사업에 있던 비율): {prec:.0%}")
        w("재현율 (실제 요구사항 중 마법사가 닿은 비율, 전체 / 사업 평균):")
        for lv in LEVELS:
            micro = ratio(sum(t["hit"][lv] for t in truth), len(truth))
            macro = sum(ratio(sum(t["hit"][lv] for t in r["truth"]), len(r["truth"])) for r in results) / len(results)
            w(f"  {LEVEL_NAME[lv]:<12} {micro:6.0%} / {macro:5.0%}")
        w(f"  → 비교 사업 어디에도(두 곳 이상) 없는 요구사항: {1 - ratio(sum(t['hit']['pool'] for t in truth), len(truth)):.0%}"
          " (기관마다 다른 내용. 비슷한 사업에서 가져올 수 없음)")
        w("분류별 재현율 (정답 수 · 체크 · 보이는 목록 · 더 보기 포함 · 비교 사업):")
        by = defaultdict(list)
        for t in truth:
            by[t["category"]].append(t)
        for cat, ts in sorted(by.items(), key=lambda kv: -len(kv[1])):
            row = "  ".join(f"{ratio(sum(t['hit'][lv] for t in ts), len(ts)):5.0%}" for lv in LEVELS)
            w(f"  {cat}  {len(ts):5}  {row}")
        why = Counter(t["why"] for t in truth if t["why"])
        w(f"비교 사업에는 있는데 목록에 안 나온 {sum(why.values())}개의 까닭:")
        for k, n in why.most_common():
            w(f"  {n:5}개  {WHY[k]}")
        scopes = Counter(r["scope"] for r in results)
        w("비교 범위: " + ", ".join(f"{k} {v}개" for k, v in scopes.items()) + " (field_biz = 같은 분야·같은 사업유형)")
        w("")
        w(f"자주 놓친 요구사항 (목록에도 없던 것, 놓친 사업 수 순 위 {top}개):")
        for n, name, cat, _, why in self.missed(results)[:top]:
            w(f"  {n:3}곳  {cat}  {name}  {('(' + WHY[why].split(':')[0] + ')') if why else '(기관 고유)'}")
        w("")
        w(f"정답에 드문 체크 요구사항 (체크했는데 실제 사업에 없던 횟수 순 위 {top}개):")
        for n, of, name, cat in self.noise(results)[:top]:
            w(f"  {n:3}/{of:<3} {cat}  {name}")

    def detail_summary(self, results):
        names = drafting._org_names()
        org_re = stdreq._org_pattern(names)
        rows, t0 = [], time.monotonic()
        for r in results:
            rows += evaluate_detail(r, org_re, names)
        cover = [x["cover"] for x in rows if "cover" in x]
        rows = [x for x in rows if "cover" not in x]
        w = self.stdout.write
        w("")
        fill, lib_n = sum(c[0] for c in cover), sum(c[1] for c in cover)
        w(f"사전이 있는 비율: 마법사 목록이 채울 수 있는 정답 요구사항 {fill}개 중 사전(공통 항목 있음)에도 있는 것 "
          f"{lib_n}개 ({ratio(lib_n, fill):.0%}). 나머지는 지금처럼 한 건에서 가져와야 함")
        w(f"== 세부내용 비교: 정답 요구사항 {len(rows)}개 (마법사 목록과 사전에 다 있고 정답 세부 항목이 2개 이상) "
          f"{time.monotonic() - t0:.0f}초 ==")
        if not rows:
            return
        w(f"{'방법':<14} {'항목 정밀도':>8} {'항목 재현율':>8} {'(엄격) 정밀도':>10} {'(엄격) 재현율':>10} {'넣은 항목':>8} "
          f"{'항목 길이':>8} {'목록 기관 이름 든 줄':>14} {'표 찌꺼기':>8}")
        for way in DETAIL_WAYS:
            xs = [x[way] for x in rows]
            n_items = sum(x["n"] for x in xs)
            prec = ratio(sum(x["hit"] for x in xs), n_items)
            rec = ratio(sum(x["covered"] for x in xs), sum(x["truth_n"] for x in xs))
            prec_s = ratio(sum(x["hit_s"] for x in xs), n_items)
            rec_s = ratio(sum(x["covered_s"] for x in xs), sum(x["truth_n"] for x in xs))
            w(f"{way:<14} {prec:8.0%} {rec:8.0%} {prec_s:10.0%} {rec_s:10.0%} {n_items / len(xs):8.1f} "
              f"{ratio(sum(x['chars'] for x in xs), n_items):8.1f} {sum(x['org'] for x in xs):14} "
              f"{sum(x['table'] > 0 for x in xs):8}")
        w("  (엄격: 짧은 항목이 그 말이 든 긴 문장과 맞는 것으로 치지 않음. 항목 길이는 띄어쓰기·기호를 뺀 글자 수. "
          "기관 이름은 등록 사업의 기관 목록에 있는 이름만 셈 — 사전은 같은 목록으로 거르므로 0 이 당연, 약칭은 못 잡음)")
        for label, keep in (("기능(SFR)", lambda c: c == "SFR"), ("비기능", lambda c: c != "SFR")):
            sub = [x for x in rows if keep(x["category"])]
            if sub:
                w(f"  {label} {len(sub)}개: " + ", ".join(
                    f"{way} 정밀도 {ratio(sum(x[way]['hit'] for x in sub), sum(x[way]['n'] for x in sub)):.0%}"
                    f"·재현율 {ratio(sum(x[way]['covered'] for x in sub), sum(x[way]['truth_n'] for x in sub)):.0%}"
                    for way in DETAIL_WAYS))

    def draft_summary(self, results):
        names = drafting._org_names()
        members = {}
        for field in {r["field"] for r in results}:
            for it in gaps.common([field], "", min_biz=gaps.MIN_POOL)["items"]:
                members[field, it["key"]] = it["members"]
        t0 = time.monotonic()
        got = [evaluate_draft(r, names, members) for r in results]
        rows = [x for g in got for x in g["rows"]]
        w = self.stdout.write
        total, matched = sum(g["items"] for g in got), sum(g["matched"] for g in got)
        w("")
        w(f"== 마법사 초안 그대로: 초안 요구사항 {total}개 (사업당 {ratio(total, len(got)):.1f}개), 정답에 명칭이 있는 것 "
          f"{matched}개 ({ratio(matched, total):.0%}), 그중 정답 세부 항목이 2개 이상 {len(rows)}개 {time.monotonic() - t0:.0f}초 ==")
        if not rows:
            return
        std = [x for x in rows if x["assist"] == Assist.STD]
        drafted = [x for x in std if x["status"] == StdRequirement.Status.DRAFTED]
        w(f"  실제 초안의 출처: 사전 {len(std)}개 (그중 'Claude 정리' {len(drafted)}개), 한 건에서 {len(rows) - len(std)}개")

        def table(title, sub, ways):
            if not sub:
                return
            w(f"-- {title}: {len(sub)}개 --")
            w(f"{'방법':<14} {'항목 정밀도':>8} {'항목 재현율':>8} {'(엄격) 정밀도':>10} {'(엄격) 재현율':>10} {'넣은 항목':>8} {'사전에서':>6}")
            for way in ways:
                xs = [x[way] for x in sub]
                n = sum(x["n"] for x in xs)
                truth_n = sum(x["truth_n"] for x in xs)
                w(f"{way:<14} {ratio(sum(x['hit'] for x in xs), n):8.0%} {ratio(sum(x['covered'] for x in xs), truth_n):8.0%} "
                  f"{ratio(sum(x['hit_s'] for x in xs), n):10.0%} {ratio(sum(x['covered_s'] for x in xs), truth_n):10.0%} "
                  f"{n / len(xs):8.1f} {sum(x['assist'] == Assist.STD for x in xs):6}")

        table("전체", rows, DRAFT_WAYS[:3])
        table("실제 초안에서 사전으로 채운 것", std, DRAFT_WAYS[:3])
        table("실제 초안에서 한 건에서 가져온 것", [x for x in rows if x["assist"] != Assist.STD], DRAFT_WAYS[:1])
        table("사전 '자동 생성' 항목", [x for x in std if x["status"] == StdRequirement.Status.AUTO], DRAFT_WAYS)
        table("사전 'Claude 정리' 항목 (정답이 철도공사가 아닌 사업)", [x for x in drafted if not x["rail"]], DRAFT_WAYS)
        table("사전 'Claude 정리' 항목 (정답이 철도공사 사업)", [x for x in drafted if x["rail"]], DRAFT_WAYS)

    @staticmethod
    def missed(results):
        """목록에도 없던 정답 요구사항을 사업 사이에서 명칭으로 묶어 많은 순 [(사업 수, 이름, 분류, 비교 사업에는 있었나)]"""
        rows = [{"id": None, "project_id": r["project"].pk, "name": t["name"], "category": "", "req_id": t["category"],
                 "detail": "", "in_pool": t["hit"]["pool"], "why": t["why"]}
                for r in results for t in r["truth"] if not t["hit"]["shown"]]
        pool_hit = {(row["project_id"], row["name"]): row["in_pool"] for row in rows}
        whys = {(row["project_id"], row["name"]): row["why"] for row in rows}
        out = []
        for c in gaps.cluster_rows(rows):
            name = max(c["names"].items(), key=lambda kv: kv[1])[0]
            cat = max(c["cats"].items(), key=lambda kv: kv[1])[0]
            in_pool = any(pool_hit.get((pk, n)) for pk in c["projects"] for n in c["names"])
            why = Counter(whys.get((pk, n)) for pk in c["projects"] for n in c["names"]) - Counter({"": 99, None: 99})
            out.append((len(c["projects"]), name, cat, in_pool, why.most_common(1)[0][0] if why else ""))
        return sorted(out, key=lambda x: (-x[0], x[1]))

    @staticmethod
    def noise(results):
        """체크했는데 정답에 없던 후보 [(없던 횟수, 체크된 횟수, 이름, 분류)]"""
        seen, miss, names = Counter(), Counter(), {}
        for r in results:
            for c in r["checked"]:
                seen[c["key"]] += 1
                miss[c["key"]] += not c["in_truth"]
                names[c["key"]] = (c["name"], c["category"])
        out = [(miss[k], seen[k], *names[k]) for k in seen if miss[k]]
        return sorted(out, key=lambda x: (-x[0], -x[0] / x[1], x[2]))

    def write_csv(self, results, top):
        out = settings.BASE_DIR / "05_산출물" / "검증"
        out.mkdir(parents=True, exist_ok=True)
        f1 = out / "마법사검증_사업별.csv"
        with open(f1, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["사업 pk", "사업명", "기관", "분야", "사업유형", "비교 범위", "비교 사업 수", "뺀 사업 수",
                        "정답 수", "체크 수", "목록 수", "체크 정밀도", "체크 재현율", "목록 재현율", "비교 사업 재현율",
                        "기능(SFR) 정답 수", "기능 목록 재현율", "비기능 목록 재현율"])
            for r in results:
                p, t, c = r["project"], r["truth"], r["checked"]
                sfr = [x for x in t if x["category"] == "SFR"]
                etc = [x for x in t if x["category"] != "SFR"]
                rec = lambda ts, lv: round(ratio(sum(x["hit"][lv] for x in ts), len(ts)), 3)   # noqa: E731
                w.writerow([p.pk, p.name, p.demand_org or p.org, r["field"], p.biz_type, r["scope"], r["pool_n"],
                            r["excluded"], len(t), len(c), r["n_shown"],
                            round(ratio(sum(x["in_truth"] for x in c), len(c)), 3),
                            rec(t, "checked"), rec(t, "shown"), rec(t, "pool"),
                            len(sfr), rec(sfr, "shown"), rec(etc, "shown")])
        f2 = out / "마법사검증_놓친요구사항.csv"
        with open(f2, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["놓친 사업 수", "요구사항", "분류", "비교 사업 두 곳 이상에는 있었나", "목록에 안 나온 까닭"])
            for n, name, cat, in_pool, why in self.missed(results):
                w.writerow([n, name, cat, "예" if in_pool else "아니오", WHY.get(why, "").split(":")[0]])
        f3 = out / "마법사검증_드문체크.csv"
        with open(f3, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["정답에 없던 횟수", "체크된 횟수", "요구사항", "분류"])
            for row in self.noise(results):
                w.writerow(row)
        self.stdout.write("")
        self.stdout.write(f"CSV: {f1}")
        self.stdout.write(f"     {f2}")
        self.stdout.write(f"     {f3}")
