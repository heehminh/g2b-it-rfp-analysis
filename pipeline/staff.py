"""관리 화면 (관리자=staff 만): 회원 관리, 기능 태그 검수, 실행 기록, 사업·요구사항 수정

Django 관리자 화면(/admin/)은 쓰지 않는다. 수정은 모두 POST 이고, 로그인하지 않았으면 로그인 화면으로,
관리자가 아니면 403 이다.

계정 안전 장치
- 자기 자신은 정지하거나 관리자 권한을 뺄 수 없다 (관리자가 아무도 없어지는 일을 막는다)
- 최고 관리자(superuser) 계정은 최고 관리자만 바꿀 수 있다. 관리자 권한을 주고 빼는 것도 최고 관리자만
- 비밀번호는 관리자가 직접 입력해서 정한다 (자동 생성해서 화면·쿠키에 남기지 않는다). 본인 것은 마이페이지에서 바꾼다
- 승인 전 신청 말고는 계정을 지우지 않는다 (작성자를 지우면 그 사람의 초안과 공유까지 같이 사라진다). 대신 정지한다
"""
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import SetPasswordForm
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import listing
from .forms import MemberEditForm, ProjectEditForm, RequirementEditForm
from .models import HotTerm, Project, Requirement, Run, Source, Tag
from .views import MEMBER_STATUS, PENDING, _status_of, staff_required


def _back(request, url_name: str) -> str:
    """처리 뒤에 돌아갈 주소: 보던 목록의 검색 조건(back)을 그대로 이어 준다 (조건만 받아 다시 만들므로 다른 주소로는 못 보낸다)"""
    params = QueryDict(request.POST.get("back", "")).urlencode()
    return reverse(url_name) + (f"?{params}" if params else "")


# ---------------------------------------------------------------- 회원

def _kind(u) -> str:
    return "최고 관리자" if u.is_superuser else ("관리자" if u.is_staff else "일반 사용자")


def _rules(actor, target) -> dict:
    """이 관리자가 이 회원에게 할 수 있는 일과, 못 하면 그 이유"""
    me = actor.pk == target.pk
    locked = target.is_superuser and not actor.is_superuser
    status = _status_of(target)
    r = {"me": me, "status": status}
    r["can_edit"] = not locked
    r["edit_reason"] = "최고 관리자 계정은 최고 관리자만 바꿀 수 있습니다." if locked else ""
    r["can_password"] = not locked and not me
    r["password_reason"] = ("최고 관리자 계정은 최고 관리자만 바꿀 수 있습니다." if locked else
                            "내 비밀번호는 마이페이지에서 바꿉니다." if me else "")
    r["can_suspend"] = status == "active" and not me and not locked
    r["can_activate"] = status == "suspended" and not locked
    r["suspend_reason"] = ("내 계정은 정지할 수 없습니다." if me and status == "active" else
                           "최고 관리자 계정은 최고 관리자만 바꿀 수 있습니다." if locked else
                           "승인 대기 계정은 '가입 승인'에서 처리합니다." if status == "pending" else "")
    r["can_grant"] = actor.is_superuser and not target.is_staff and not target.is_superuser and status == "active"
    r["can_revoke"] = actor.is_superuser and target.is_staff and not target.is_superuser and not me
    r["staff_reason"] = ("관리자 권한은 최고 관리자만 주고 뺄 수 있습니다." if not actor.is_superuser else
                         "내 관리자 권한은 뺄 수 없습니다." if me else
                         "최고 관리자는 이미 모든 권한이 있습니다." if target.is_superuser else
                         "사용 중인 계정에만 관리자 권한을 줄 수 있습니다." if status != "active" and not target.is_staff else "")
    return r


@staff_required
def member_detail(request, pk):
    target = get_object_or_404(get_user_model().objects.select_related("profile"), pk=pk)
    rules = _rules(request.user, target)
    info_form = MemberEditForm(instance=target)
    pw_form = SetPasswordForm(target)
    if request.method == "POST":
        action = request.POST.get("action", "")
        ok = False
        if action == "info":
            if not rules["can_edit"]:
                messages.error(request, rules["edit_reason"])
            else:
                info_form = MemberEditForm(request.POST, instance=target)
                if info_form.is_valid():
                    info_form.save()
                    messages.info(request, "회원 정보를 저장했습니다.")
                    ok = True
        elif action == "password":
            if not rules["can_password"]:
                messages.error(request, rules["password_reason"])
            else:
                pw_form = SetPasswordForm(target, request.POST)
                if pw_form.is_valid():
                    pw_form.save()
                    messages.info(request, "비밀번호를 바꿨습니다. 새 비밀번호는 직접 전달해 주세요.")
                    ok = True
        elif action == "suspend":
            if rules["can_suspend"]:
                target.is_active = False
                target.save(update_fields=["is_active"])
                messages.info(request, f"{target.get_username()}님의 계정을 정지했습니다. 지금 접속 중이어도 바로 로그아웃됩니다.")
                ok = True
            else:
                messages.error(request, rules["suspend_reason"] or "정지할 수 없는 계정입니다.")
        elif action == "activate":
            if rules["can_activate"]:
                target.is_active = True
                target.save(update_fields=["is_active"])
                messages.info(request, f"{target.get_username()}님의 정지를 풀었습니다.")
                ok = True
            else:
                messages.error(request, "정지를 풀 수 없는 계정입니다.")
        elif action in ("grant_staff", "revoke_staff"):
            if (action == "grant_staff" and rules["can_grant"]) or (action == "revoke_staff" and rules["can_revoke"]):
                target.is_staff = action == "grant_staff"
                target.save(update_fields=["is_staff"])
                messages.info(request, f"{target.get_username()}님을 " + ("관리자로 지정했습니다." if target.is_staff else "관리자에서 뺐습니다."))
                ok = True
            else:
                messages.error(request, rules["staff_reason"] or "관리자 권한을 바꿀 수 없는 계정입니다.")
        if ok:
            return redirect("pipeline:member_detail", pk=target.pk)
        rules = _rules(request.user, target)
    target.status_label = MEMBER_STATUS[_status_of(target)][0]
    return render(request, "pipeline/member_detail.html", {
        "t": target, "kind": _kind(target), "rules": rules, "info_form": info_form, "pw_form": pw_form, "tab": "list",
        "n_drafts": target.drafts.count(), "n_shared": target.shared_drafts.count()},
        status=400 if request.method == "POST" and (info_form.errors or pw_form.errors) else 200)


# ---------------------------------------------------------------- 기능 태그 검수

TAG_PER_PAGE = 50


@staff_required
def hot_terms_review(request):
    """핫 용어 관리: 잡음은 '제외', 별칭은 직접 고침 (제외한 용어는 다시 수집해도 살아나지 않음)"""
    if request.method == "POST":
        t = HotTerm.objects.filter(pk=request.POST.get("term")).first()
        status = request.POST.get("status")
        aliases = " | ".join(a.strip() for a in (request.POST.get("aliases") or "").split("|") if a.strip())
        if t is None:
            messages.error(request, "용어를 찾지 못했습니다. 이미 지워졌을 수 있습니다.")
        elif status not in HotTerm.Status.values or len(aliases) > 300:
            messages.error(request, "상태가 올바르지 않거나 별칭이 너무 깁니다(300자 이내).")
        else:
            t.status, t.aliases = status, aliases.replace(" | ", "|")
            t.save(update_fields=["status", "aliases", "updated"])
            messages.info(request, f"'{t.name}' 을(를) 저장했습니다.")
        return redirect(_back(request, "pipeline:hot_terms_review"))
    status = request.GET.get("status") if request.GET.get("status") in HotTerm.Status.values else ""
    qs = HotTerm.objects.all()
    if status:
        qs = qs.filter(status=status)
    page = listing.paginate(request, qs, listing.per_page(request, 50))
    return render(request, "pipeline/hot_terms_review.html", {
        "page": page, "status": status, "statuses": HotTerm.Status.choices, "tab": "hot",
        "back": request.GET.urlencode()})


@staff_required
def tags_review(request):
    """검수 안 된 태그를 걸러서 이름을 고치고 검수 완료로 표시"""
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "save":
            tag = Tag.objects.filter(pk=request.POST.get("tag")).first()
            name = (request.POST.get("name") or "").strip()
            if tag is None:
                messages.error(request, "태그를 찾지 못했습니다. 이미 지워졌을 수 있습니다.")
            elif not name or len(name) > 100:
                messages.error(request, "태그 이름은 1~100자로 적어 주세요.")
            else:
                tag.name, tag.reviewed = name, request.POST.get("reviewed") == "1"
                if name != Tag.objects.filter(pk=tag.pk).values_list("name", flat=True).first():
                    tag.method = Tag.Method.MANUAL  # 사람이 이름을 바꾼 태그
                try:
                    with transaction.atomic():
                        tag.save()
                    messages.info(request, "태그를 저장했습니다.")
                except IntegrityError:
                    messages.error(request, f"같은 요구사항에 '{name}' 태그가 이미 있어 바꾸지 못했습니다.")
        elif action == "review_page":
            ids = [int(i) for i in request.POST.getlist("ids") if i.isdigit()]
            n = Tag.objects.filter(pk__in=ids, reviewed=False).update(reviewed=True)
            messages.info(request, f"이 쪽의 태그 {n}개를 검수 완료로 표시했습니다.")
        return redirect(_back(request, "pipeline:tags_review"))
    g = request.GET
    reviewed = g.get("reviewed") if g.get("reviewed") in ("yes", "no") else ""
    method = g.get("method") if g.get("method") in Tag.Method.values else ""
    q = (g.get("q") or "").strip()
    version = (g.get("version") or "").strip()
    qs = Tag.objects.select_related("requirement__project")
    if reviewed:
        qs = qs.filter(reviewed=reviewed == "yes")
    if method:
        qs = qs.filter(method=method)
    if version:
        qs = qs.filter(rule_version=version)
    for term in q.split():
        qs = qs.filter(Q(name__icontains=term) | Q(requirement__name__icontains=term))
    page = listing.paginate(request, qs.order_by("reviewed", "name", "pk"), listing.per_page(request, TAG_PER_PAGE))
    versions = [v for v in Tag.objects.order_by().values_list("rule_version", flat=True).distinct() if v]
    return render(request, "pipeline/tags_review.html", {
        "page": page, "q": q, "reviewed": reviewed, "method": method, "version": version, "versions": versions,
        "methods": Tag.Method.choices, "unreviewed": Tag.objects.filter(reviewed=False).count(), "tab": "tags",
        "back": request.GET.urlencode()})


# ---------------------------------------------------------------- 실행 기록

RUN_PER_PAGE = 50


@staff_required
def runs(request):
    """수집·분류 같은 작업의 실행 기록 (조회만)"""
    g = request.GET
    kind = (g.get("kind") or "").strip()
    status = g.get("status") if g.get("status") in Run.Status.values else ""
    source = g.get("source") if g.get("source") in Source.values else ""
    qs = Run.objects.all()
    if kind:
        qs = qs.filter(kind=kind)
    if status:
        qs = qs.filter(status=status)
    if source:
        qs = qs.filter(source=source)
    page = listing.paginate(request, qs.order_by("-started", "-pk"), listing.per_page(request, RUN_PER_PAGE))
    labels = dict(Source.choices)
    for r in page:
        r.source_label = labels.get(r.source, r.source)
        r.counts_text = " · ".join(f"{k} {v}" for k, v in (r.counts or {}).items())
    kinds = list(Run.objects.order_by().values_list("kind", flat=True).distinct())
    return render(request, "pipeline/runs.html", {
        "page": page, "kind": kind, "status": status, "source": source, "kinds": sorted(kinds),
        "statuses": Run.Status.choices, "sources": [(v, l) for v, l in Source.choices], "tab": "runs"})


# ---------------------------------------------------------------- 사업·요구사항 수정

@staff_required
def project_edit(request, pk):
    p = get_object_or_404(Project, pk=pk)
    form = ProjectEditForm(request.POST or None, instance=p)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.info(request, "사업 정보를 저장했습니다.")
        return redirect("pipeline:project_detail", pk=p.pk)
    return render(request, "pipeline/form_page.html", {
        "title": "사업 정보 수정", "sub": p.name, "form": form, "back_url": reverse("pipeline:project_detail", args=[p.pk]),
        "note": "묶음 키(재공고·변경공고를 같은 사업으로 묶는 기준)는 여기서 바꿀 수 없습니다."})


@staff_required
def requirement_edit(request, pk):
    r = get_object_or_404(Requirement.objects.select_related("project"), pk=pk)
    form = RequirementEditForm(request.POST or None, instance=r)
    back = reverse("pipeline:project_detail", args=[r.project_id]) + f"#req-{r.pk}"
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.info(request, "요구사항을 저장했습니다.")
        return redirect(back)
    return render(request, "pipeline/form_page.html", {
        "title": "요구사항 수정", "sub": f"{r.project.name} · {r.req_id}", "form": form, "back_url": back,
        "delete_url": reverse("pipeline:requirement_delete", args=[r.pk]),
        "delete_confirm": f"{r.req_id} 요구사항을 지울까요? 붙어 있는 기능 태그도 같이 지워집니다."})


@staff_required
@require_POST
def requirement_delete(request, pk):
    r = get_object_or_404(Requirement, pk=pk)
    project_id, label = r.project_id, r.req_id
    r.delete()
    messages.info(request, f"{label} 요구사항을 지웠습니다.")
    return redirect("pipeline:project_detail", pk=project_id)
