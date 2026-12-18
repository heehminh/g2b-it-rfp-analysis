"""월간 동향 리포트 화면 (로그인한 직원 모두 볼 수 있고, 생성 버튼도 누를 수 있다)"""
import re
from collections import Counter

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import newstrend, report
from .models import HotTerm, PolicyIgnore, Report

MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


KW_LABELS = [("watch", "업계 동향 용어 — IT 뉴스 기반 기술 용어", "IT 뉴스에서 추출해 등록한 용어. 요구사항 명칭·정의·세부내용 기준, 1개 사업부터 표시"),
             ("new", "신규 키워드 — RFP 반영 검토", "직전 구간 미출현, 최근 구간 등장"),
             ("up", "증가 키워드 — 표준화 진행", "포함 사업 비율 상승"),
             ("steady", "상용 키워드 — 변화 분석 제외", "두 구간 모두 빈출이거나 상투어로 등록된 키워드"),
             ("down", "감소 키워드 — 노후 요구 가능성", "포함 사업 비율 하락"),
             ("gone", "소멸 키워드 — 기존 RFP 갱신 검토", "직전 구간에만 출현")]


# 1부 2×2 칸 (화면 순서: 위 왼쪽부터. 가로 = 보도량, 세로 = 제안요청서 반영)
QUAD_CELLS = [("settled", "정착", "보도 적음 · RFP 많음 — 이미 표준 요구"),
              ("main", "주류", "보도 많음 · RFP 많음 — 빠지면 뒤처짐"),
              ("watch", "관망", "보도 적음 · RFP 적음"),
              ("early", "검토 후보", "보도 많음 · RFP 적음 — 곧 RFP 에 나올 말")]


def _groups(k, keys=None):
    return [(label, k[key], hint) for key, label, hint in KW_LABELS if not keys or key in keys]


@login_required
def report_view(request):
    months = list(Report.objects.values_list("month", flat=True))
    month = request.GET.get("month", "")
    obj = Report.objects.filter(month=month).first() if MONTH.match(month) else (
        Report.objects.first())
    ctx = {"months": months, "report": obj, "default_month": report.previous_month(),
           "pending_months": report.in_progress_months() if months else set()}
    if obj:
        # T-6: 그 달이 끝나기 전에 만든 리포트는 '진행 중(○일까지 자료)' — 달이 끝난 뒤 첫 매일 수집에서 다시 만들어짐
        ctx.update(in_progress=report.made_before_month_end(obj), as_of=report.as_of(obj))
        d = report.without_ignored_watch(obj.data)   # 만든 뒤 '제외'한 업계 동향 용어는 2부에서도 뺌
        news = newstrend.current_definitions(newstrend.without_ignored(d.get("news") or {}))   # 만든 뒤 '제외'한 용어는 빼고, 설명은 지금 것으로
        kw_groups = _groups(d["keywords"], ("watch", "new", "up", "down", "gone"))
        all_groups = _groups(d["keywords_all"], ("new", "up", "down"))
        common_groups = _groups(d["keywords"], ("steady",))
        count = lambda gs: len({r["k"] for _l, rows, _h in gs for r in rows})
        # T-8: ISP·컨설팅, 감리는 따로 비교한 것 (2026-12-17 이전 리포트에는 없음)
        biz_cards = [{"biz": b, "k": k, "groups": _groups(k, ("new", "up", "down", "gone")),
                      "n": count(_groups(k, ("new", "up", "down", "gone")))}
                     for b, k in (d.get("by_biz") or {}).items() if k.get("projects")]
        ctx.update(
            det={"kw": count(kw_groups), "common": count(common_groups), "all": count(all_groups)},   # 2부 자세히 카드의 숫자
            news=news, rfp_terms=sum(1 for t in news.get("terms", []) if t.get("rfp")),   # 1부 자세히 카드: 제안요청서에 나온 용어 수
            cloud=newstrend.cloud_rows(news), p1=newstrend.charts(news),
            d=d, one=report.overview(d["keywords"], d.get("fields"), d.get("sectors")) if d["keywords"].get("enough") else None, kw_groups=kw_groups, all_groups=all_groups, common_groups=common_groups,
            biz_cards=biz_cards, quad_cells=QUAD_CELLS,
            bud=report.budget_view(d["budget"]) if d.get("budget") else {},
            pol_ignored=_policy_ignored(obj.month) if request.user.is_staff else [],   # 관리자: '제외'한 제도·지침 묶음 (되돌리기용)
            bun=d.get("bundles") or {}, bun_view=report.bundle_view(d["bundles"]) if d.get("bundles") else {},   # T-11 요구사항 묶음   # T-10 사업 금액·평가 비율 (2026-12-17 이전 리포트에는 없음)
        )
    return render(request, "pipeline/report.html", ctx)


@login_required
def report_sector(request):
    """리포트 2부 분야 하나의 사업(제안요청서) 목록: ?month=YYYY-MM&name=분야[&biz=사업유형][&period=prev]
    분야 막대와 같은 구간(리포트의 비교 구간)·같은 사업. 분야는 지금 규칙으로 다시 판정"""
    month = request.GET.get("month", "")
    obj = get_object_or_404(Report, month=month) if MONTH.match(month) else None
    name = request.GET.get("name", "")
    if obj is None or name not in report.SECTOR_NAMES:
        raise Http404("리포트 월과 분야를 확인해 주세요.")
    k = obj.data["keywords"]
    prev = request.GET.get("period") == "prev"
    rows = report.sector_projects(report.month_start(month), k["months"], name, prev=prev)
    counts = Counter(r["biz"] for r in rows)
    biz = request.GET.get("biz", "")
    if biz not in counts:
        biz = ""
    shown = [r for r in rows if r["biz"] == biz] if biz else rows
    bun = obj.data.get("bundles") or {}   # sb = 이 분야 요구사항 묶음 (2026-12-18 이후 리포트에만)
    return render(request, "pipeline/report_sector.html", {
        "report": obj, "name": name, "bun": bun, "sb": (bun.get("by_sector") or {}).get(name), "rows": shown, "total": len(rows), "biz": biz, "prev": prev, "k": k,
        "hint": report.SECTOR_HINT.get(name, ""),
        "bizs": [{"biz": b, "n": counts[b], "color": report.BIZ_COLORS[b]} for b in report.BIZ_ORDER if counts[b]],
        "others": [n for n in report.SECTOR_NAMES if n != name]})


@login_required
@require_POST
def report_generate(request):
    month = request.POST.get("month", "")
    if not MONTH.match(month):
        messages.error(request, "대상 월을 YYYY-MM 으로 골라 주세요.")
        return redirect("pipeline:report")
    obj = report.generate(month, user=request.user)
    messages.success(request, f"{month} 리포트를 새로 만들었습니다.")
    return redirect(reverse("pipeline:report") + f"?month={obj.month}")


def _term_url(name: str, month: str = "") -> str:
    from .templatetags.ui import term_url
    return term_url(name, month if MONTH.match(month or "") else "")


def _find_term(name: str):
    name = (name or "").strip()
    if not name:
        raise Http404("용어를 지정해 주세요.")
    return HotTerm.objects.filter(name=name).first() or get_object_or_404(HotTerm, name__iexact=name)


@login_required
def term_detail_old(request, pk=None):
    """예전 주소 /trends/term/<번호>/, /trends/term/?term=용어 → /trends/term?word=용어"""
    h = get_object_or_404(HotTerm, pk=pk) if pk else _find_term(request.GET.get("term"))
    return redirect(_term_url(h.name, request.GET.get("month", "")), permanent=True)


@login_required
def term_detail(request):
    """업계 동향 용어 하나 (?word=용어): 무엇인지(설명) · 월별 기사 수 · 기사 · 그 말이 나온 제안요청서·사업"""
    h = _find_term(request.GET.get("word"))
    return render(request, "pipeline/term_detail.html", {"t": h, "p": newstrend.term_page(h),
                  "ignored": h.status == HotTerm.Status.IGNORED,
                  "back": request.GET.get("month", "") if MONTH.match(request.GET.get("month", "")) else ""})


@login_required
@require_POST
def term_remove(request):
    """관리자: 용어를 '제외' (지우지 않고 제외 상태로 둠 — 다시 수집해도 살아나지 않고, 저장된 리포트 화면에서도 빠짐).
    되돌리기는 관리 > 업계 동향 용어에서 상태를 바꾸면 됨"""
    h = _find_term(request.POST.get("word"))
    if not request.user.is_staff:
        messages.error(request, "관리자만 용어를 제거할 수 있습니다.")
        return redirect(_term_url(h.name, request.POST.get("month", "")))
    h.status = HotTerm.Status.IGNORED
    h.save(update_fields=["status", "updated"])
    newstrend.week_forget()
    messages.info(request, f"'{h.name}' 을(를) 업계 동향 용어에서 제거했습니다. 다시 수집해도 살아나지 않습니다.")
    back = request.POST.get("month", "")
    return redirect(reverse("pipeline:report") + (f"?month={back}" if MONTH.match(back) else ""))


# ---------------------------------------------------------------- 제도·지침 변화: 잡음 묶음 제외·되돌리기 (관리자)

def _policy_ignored(month: str) -> list[dict]:
    """그 달에 '제외'한 묶음 [{rep, title, n}] (최근 제외한 것 먼저)"""
    out = {}
    for p in PolicyIgnore.objects.filter(month=month):
        out.setdefault(p.rep, {"rep": p.rep, "title": p.title, "n": 0})["n"] += 1
    return list(out.values())


def _policy_back(month: str):
    return redirect(reverse("pipeline:report") + f"?month={month}#rp-pol-h")


@login_required
@require_POST
def policy_ignore(request):
    """관리자: 리포트 '제도·지침 변화' 표에서 잡음 묶음을 '제외' — 묶음 기사 링크를 모두 저장해 다시 계산해도 안 나오게 하고,
    그 달 표만 바로 다시 계산 (AI 해설 등 다른 칸은 그대로). 되돌리기는 표 아래 '제외한 묶음'에서"""
    month = request.POST.get("month", "")
    obj = get_object_or_404(Report, month=month) if MONTH.match(month) else None
    if obj is None:
        raise Http404("리포트 월이 올바르지 않습니다.")
    if not request.user.is_staff:
        messages.error(request, "관리자만 제외할 수 있습니다.")
        return _policy_back(month)
    link = request.POST.get("link", "")
    g = next((g for g in (obj.data.get("policy") or {}).get("items", []) if g.get("link") == link), None)
    if g is None:
        messages.error(request, "그 묶음을 찾지 못했습니다. 이미 제외했거나 표가 새로 계산됐을 수 있습니다.")
        return _policy_back(month)
    links = g.get("links") or [link] + [x["link"] for x in g.get("more", [])]   # 'links' 없는 예전 리포트: 보이는 기사만
    for x in dict.fromkeys(links):
        PolicyIgnore.objects.update_or_create(link=x, defaults={"rep": link, "title": g["title"][:500], "month": month,
                                                                "by": request.user})
    report.add_policy(obj)
    messages.info(request, f"제도·지침 변화에서 '{g['title'][:60]}' 묶음(기사 {len(set(links))}건)을 제외했습니다. 다시 계산해도 나오지 않습니다.")
    return _policy_back(month)


@login_required
@require_POST
def policy_restore(request):
    """관리자: '제외'한 제도·지침 묶음을 되돌리고 그 달 표를 다시 계산"""
    month = request.POST.get("month", "")
    obj = get_object_or_404(Report, month=month) if MONTH.match(month) else None
    if obj is None:
        raise Http404("리포트 월이 올바르지 않습니다.")
    if not request.user.is_staff:
        messages.error(request, "관리자만 되돌릴 수 있습니다.")
        return _policy_back(month)
    n, _ = PolicyIgnore.objects.filter(rep=request.POST.get("rep", ""), month=month).delete()
    if n:
        report.add_policy(obj)
        messages.info(request, f"제외했던 묶음(기사 {n}건)을 되돌렸습니다.")
    else:
        messages.error(request, "되돌릴 묶음을 찾지 못했습니다.")
    return _policy_back(month)
