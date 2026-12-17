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
from .models import HotTerm, Report

MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


KW_LABELS = [("watch", "업계 동향 용어 — IT 뉴스에서 뜨는 기술 용어", "IT 용어 사전(IT 뉴스에서 뽑은 업계 동향 용어, 관리 화면에서 편집)에 올린 말. 요구사항 명칭·정의·세부내용에서 찾고 1개 사업에만 나와도 보여 줌"),
             ("new", "새로 나온 말 — 내 RFP에 넣을지 검토", "이전 구간에는 없었는데 최근 구간에 등장"),
             ("up", "늘어난 말 — 점점 표준이 되는 요구", "비중이 올라감"),
             ("steady", "늘 쓰는 말 — 변화 목록에서 뺀 흔한 말", "이전·최근 모두 흔하거나 등록부에 올린 말"),
             ("down", "줄어든 말 — 낡았을 수 있음", "비중이 내려감"),
             ("gone", "사라진 말 — 내 RFP에 있으면 갱신·삭제 검토", "이전에만 있었음")]


def _groups(k, keys=None):
    return [(label, k[key], hint) for key, label, hint in KW_LABELS if not keys or key in keys]


@login_required
def report_view(request):
    months = list(Report.objects.values_list("month", flat=True))
    month = request.GET.get("month", "")
    obj = Report.objects.filter(month=month).first() if MONTH.match(month) else (
        Report.objects.first())
    ctx = {"months": months, "report": obj, "default_month": report.previous_month()}
    if obj:
        d = obj.data
        news = newstrend.current_definitions(newstrend.without_ignored(d.get("news") or {}))   # 만든 뒤 '제외'한 용어는 빼고, 설명은 지금 것으로
        kw_groups = _groups(d["keywords"], ("watch", "new", "up", "down", "gone"))
        all_groups = _groups(d["keywords_all"], ("new", "up", "down"))
        common_groups = _groups(d["keywords"], ("steady",))
        count = lambda gs: len({r["k"] for _l, rows, _h in gs for r in rows})
        ctx.update(
            det={"kw": count(kw_groups), "common": count(common_groups), "all": count(all_groups)},   # 2부 자세히 카드의 숫자
            news=news, cloud=newstrend.cloud_rows(news), p1=newstrend.charts(news),
            d=d, one=report.overview(d["keywords"], d.get("fields"), d.get("sectors")) if d["keywords"].get("enough") else None, kw_groups=kw_groups, all_groups=all_groups, common_groups=common_groups,
        )
        if months and obj.month == months[0]:   # '이번 주 뜨는 용어'는 지금 이야기라 가장 최근 리포트에만 (메뉴 '업계 동향 용어'를 빼며 옮김)
            try:
                ctx.update(wk=newstrend.week_cached(), wk_rise=newstrend.WEEK_RISE)
            except Exception:              # 덤: 실패해도 리포트는 그대로
                pass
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
    return render(request, "pipeline/report_sector.html", {
        "report": obj, "name": name, "rows": shown, "total": len(rows), "biz": biz, "prev": prev, "k": k,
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
