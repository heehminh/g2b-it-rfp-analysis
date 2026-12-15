"""관리 화면 (관리자=staff 만): 회원 관리, 기능 태그 검수, 실행 기록, 사업·요구사항 수정

Django 관리자 화면(/admin/)은 쓰지 않는다. 수정은 모두 POST 이고, 로그인하지 않았으면 로그인 화면으로,
관리자가 아니면 403 이다.

계정 안전 장치
- 자기 자신은 정지하거나 관리자 권한을 뺄 수 없다 (관리자가 아무도 없어지는 일을 막는다)
- 최고 관리자(superuser) 계정은 최고 관리자만 변경할 수 있다. 관리자 권한을 부여하고 해제하는 것도 최고 관리자만
- 비밀번호는 관리자가 직접 입력해서 정한다 (자동 생성해서 화면·쿠키에 남기지 않는다). 본인 것은 마이페이지에서 변경한다
- 정지할 때 그 사람이 쓴 초안은 같은 부서의 다른 사람에게 넘겨야 한다. 넘길 사람을 고르지 않으면(또는 같은 부서가 아니면) 정지되지 않는다.
  다른 부서 사람도 사용 중인 회원이면 고를 수 있다(목록에서 같은 부서가 먼저, 이름·사번으로 검색). 고르지 않으면 정지되지 않는다.
  쓴 초안이 하나도 없으면 이관할 것이 없으므로 고르지 않아도 된다
- 승인 전 신청 말고는 계정을 지우지 않는다 (작성자를 지우면 그 사람의 초안과 공유까지 같이 사라진다). 대신 정지한다
"""
import re
from datetime import date
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import SetPasswordForm
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import gaps, hotterms, listing, stdreq, termdefs
from .forms import MemberEditForm, ProjectEditForm, RequirementEditForm
from . import collab
from .models import Draft, DraftMember, HotTerm, Project, Requirement, Run, Source, StdRequirement, Tag
from .views import MEMBER_STATUS, PENDING, _status_of, mark_approved, staff_required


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
    r["edit_reason"] = "최고 관리자 계정은 최고 관리자만 변경할 수 있습니다." if locked else ""
    r["can_password"] = not locked and not me
    r["password_reason"] = ("최고 관리자 계정은 최고 관리자만 변경할 수 있습니다." if locked else
                            "내 비밀번호는 마이페이지에서 바꿉니다." if me else "")
    r["can_suspend"] = status == "active" and not me and not locked
    r["can_activate"] = status == "suspended" and not locked
    r["suspend_reason"] = ("내 계정은 정지할 수 없습니다." if me and status == "active" else
                           "최고 관리자 계정은 최고 관리자만 변경할 수 있습니다." if locked else
                           "승인 대기 계정은 '가입 승인'에서 처리합니다." if status == "pending" else "")
    r["can_grant"] = actor.is_superuser and not target.is_staff and not target.is_superuser and status == "active"
    r["can_revoke"] = actor.is_superuser and target.is_staff and not target.is_superuser and not me
    r["staff_reason"] = ("관리자 권한은 최고 관리자만 부여하고 해제할 수 있습니다." if not actor.is_superuser else
                         "내 관리자 권한은 뺄 수 없습니다." if me else
                         "최고 관리자는 이미 모든 권한이 있습니다." if target.is_superuser else
                         "사용 중인 계정에만 관리자 권한을 줄 수 있습니다." if status != "active" and not target.is_staff else "")
    return r


_TAIL_ID = re.compile(r"\(([^()]+)\)\s*$")


def transfer_candidates(target) -> list:
    """초안을 이관받을 수 있는 사람 [(사용자, 같은 부서인가)]: 사용 중인 모든 회원, 같은 부서가 먼저"""
    dept = collab.department_of(target)
    users = (get_user_model().objects.filter(is_active=True).exclude(pk=target.pk)
             .select_related("profile").order_by("profile__department", "first_name", "username"))
    rows = [(u, bool(dept) and collab.department_of(u) == dept) for u in users]
    return sorted(rows, key=lambda r: not r[1])        # 안정 정렬: 같은 부서가 앞, 나머지는 부서·이름순 그대로


def transfer_text(user, same: bool, has_dept: bool) -> str:
    """검색 상자에 보이는 글: '[같은 부서] 경영지원팀 이동료(230002)'"""
    tag = ("[같은 부서] " if same else "[다른 부서] ") if has_dept else ""
    return tag + collab.label(user)


def pick_candidate(cands, text: str):
    """입력한 글(목록에서 고른 글 전체, 또는 사번)에 해당하는 후보. 후보가 아니면 None"""
    text = (text or "").strip()
    m = _TAIL_ID.search(text)
    username = m.group(1) if m else text
    return next((u for u, _ in cands if u.get_username() == username), None)


def suspend_member(target, new_owner) -> int:
    """계정을 정지하면서 쓴 초안을 new_owner 에게 넘김. 한 번에 처리하고 넘긴 초안 수를 돌려줌"""
    with transaction.atomic():
        ids = list(Draft.objects.filter(owner=target).values_list("pk", flat=True))
        if ids and new_owner is None:
            raise ValueError("쓴 초안이 있으면 이관받을 사람이 필요합니다")   # 화면에서 이미 걸러짐 (그 사이 초안이 생긴 경우 대비)
        if ids:
            # 받는 사람이 이미 공유받은 초안이면 공유 목록에서 빼서 작성자와 중복되지 않게 함 (자리도 하나 비워짐)
            DraftMember.objects.filter(draft_id__in=ids, user=new_owner).delete()
            Draft.objects.filter(pk__in=ids).update(owner=new_owner)
        target.is_active = False
        target.save(update_fields=["is_active"])
        mark_approved(target)   # 사용 중이던 계정이므로, 로그인 전이었어도 정지 후 '승인 대기'로 보이지 않게
    return len(ids)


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
                    messages.info(request, "비밀번호를 변경했습니다. 새 비밀번호는 직접 전달해 주세요.")
                    ok = True
        elif action == "suspend":
            if not rules["can_suspend"]:
                messages.error(request, rules["suspend_reason"] or "정지할 수 없는 계정입니다.")
            else:
                n = target.drafts.count()
                cands = transfer_candidates(target)
                chosen = pick_candidate(cands, request.POST.get("transfer_to", ""))
                if n and chosen is None:
                    messages.error(request, f"{target.get_username()}님이 쓴 초안 {n:,}개를 이관받을 사람을 골라야 정지할 수 있습니다. "
                                            "목록에서 고르거나 이름·사번을 입력해 주세요(같은 부서가 먼저 나옵니다).")
                else:
                    moved = suspend_member(target, chosen if n else None)
                    tail = f" 초안 {moved:,}개는 {collab.label(chosen)}님에게 이관했습니다." if moved else ""
                    if moved and collab.department_of(chosen) != collab.department_of(target):
                        tail += " (다른 부서입니다.)"
                    messages.info(request, f"{target.get_username()}님의 계정을 정지했습니다. 지금 접속 중이어도 바로 로그아웃됩니다." + tail)
                    ok = True
        elif action == "activate":
            if rules["can_activate"]:
                target.is_active = True
                target.save(update_fields=["is_active"])
                messages.info(request, f"{target.get_username()}님의 정지를 해제했습니다.")
                ok = True
            else:
                messages.error(request, "정지를 해제할 수 없는 계정입니다.")
        elif action in ("grant_staff", "revoke_staff"):
            if (action == "grant_staff" and rules["can_grant"]) or (action == "revoke_staff" and rules["can_revoke"]):
                target.is_staff = action == "grant_staff"
                target.save(update_fields=["is_staff"])
                messages.info(request, f"{target.get_username()}님을 " + ("관리자로 지정했습니다." if target.is_staff else "관리자 권한을 해제했습니다."))
                ok = True
            else:
                messages.error(request, rules["staff_reason"] or "관리자 권한을 변경할 수 없는 계정입니다.")
        if ok:
            return redirect("pipeline:member_detail", pk=target.pk)
        rules = _rules(request.user, target)
    target.status_label = MEMBER_STATUS[_status_of(target)][0]
    return render(request, "pipeline/member_detail.html", {
        "t": target, "kind": _kind(target), "rules": rules, "info_form": info_form, "pw_form": pw_form, "tab": "list",
        "n_drafts": target.drafts.count(), "n_shared": target.shared_drafts.count(),
        "candidates": [(transfer_text(u, same, bool(collab.department_of(target))), same) for u, same in transfer_candidates(target)],
        "dept": collab.department_of(target)},
        status=400 if request.method == "POST" and (info_form.errors or pw_form.errors) else 200)


# ---------------------------------------------------------------- 기능 태그 검수

TAG_PER_PAGE = 50


@staff_required
def hot_terms_review(request):
    """업계 동향 용어 관리: 잡음은 '제외', 별칭·뉴스 검색어·설명은 직접 고침, 자동으로 안 잡히는 용어는 직접 더함
    (제외한 용어는 다시 수집해도 살아나지 않음)"""
    if request.method == "POST":
        def clean_aliases(raw):
            return "|".join(a.strip() for a in (raw or "").split("|") if a.strip())
        aliases = clean_aliases(request.POST.get("aliases"))
        search = (request.POST.get("search") or "").strip()
        definition = re.sub(r"\s+", " ", request.POST.get("definition") or "").strip()
        status = request.POST.get("status")
        t = None
        if len(aliases) > 300 or len(search) > 100 or len(definition) > 1000:
            messages.error(request, "별칭은 300자, 뉴스 검색어는 100자, 설명은 1000자 이내로 적어 주세요.")
        elif status not in HotTerm.Status.values:
            messages.error(request, "상태가 올바르지 않습니다.")
        elif request.POST.get("action") == "add":
            name = re.sub(r"\s+", " ", request.POST.get("name") or "").strip()
            if not name or len(name) > 100:
                messages.error(request, "용어 이름을 1~100자로 적어 주세요.")
            elif HotTerm.objects.filter(name__iexact=name).exists():
                t = HotTerm.objects.get(name__iexact=name)
                messages.error(request, f"'{t.name}' 은(는) 이미 있습니다. 아래 목록에서 고쳐 주세요.")
            else:
                t = HotTerm.objects.create(name=name, aliases=aliases or hotterms.exact_alias(name), search=search,
                                           definition=definition, definition_by="manual" if definition else "",
                                           status=status, last_seen=date.today())
                messages.info(request, f"'{t.name}' 을(를) 더했습니다." + (" 승인한 용어는 다음 수집부터 Google 뉴스에서도 찾습니다."
                                                                       if status == HotTerm.Status.APPROVED else ""))
        else:
            t = HotTerm.objects.filter(pk=request.POST.get("term")).first()
            if t is None:
                messages.error(request, "용어를 찾지 못했습니다. 이미 지워졌을 수 있습니다.")
            else:
                if definition != (t.definition or ""):
                    t.definition_by = "manual" if definition else ""
                t.status, t.aliases, t.search, t.definition = status, aliases, search, definition
                t.save(update_fields=["status", "aliases", "search", "definition", "definition_by", "updated"])
                messages.info(request, f"'{t.name}' 을(를) 저장했습니다.")
        params = QueryDict(request.POST.get("back", ""), mutable=True)
        params.pop("hl", None)
        if t is not None:                                  # 방금 저장한 줄을 배경색으로 표시
            params["hl"] = t.pk
        url = reverse("pipeline:hot_terms_review")
        return redirect(url + (f"?{params.urlencode()}" if params else ""))
    status = request.GET.get("status") if request.GET.get("status") in HotTerm.Status.values else ""
    q = (request.GET.get("q") or "").strip()
    hl = request.GET.get("hl", "")
    hl = int(hl) if hl.isdigit() else None
    back = request.GET.copy()
    back.pop("hl", None)
    qs = HotTerm.objects.all()
    if status:
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(aliases__icontains=q))
    page = listing.paginate(request, qs, listing.per_page(request, 50))
    for t in page:
        t.builtin_def = termdefs.builtin(t.name)
    return render(request, "pipeline/hot_terms_review.html", {
        "page": page, "status": status, "statuses": HotTerm.Status.choices, "tab": "hot", "q": q,
        "back": back.urlencode(), "hl": hl})


@staff_required
def tags_review(request):
    """검수 안 된 태그를 걸러서 이름을 고치고 검수 완료로 표시"""
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "save":
            tag = Tag.objects.filter(pk=request.POST.get("tag")).first()
            name = (request.POST.get("name") or "").strip()
            if tag is None:
                messages.error(request, "태그를 찾지 못했습니다. 이미 삭제되었을 수 있습니다.")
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
                    messages.error(request, f"같은 요구사항에 '{name}' 태그가 이미 있어 변경하지 못했습니다.")
        elif action == "review_page":
            ids = [int(i) for i in request.POST.getlist("ids") if i.isdigit()]
            n = Tag.objects.filter(pk__in=ids, reviewed=False).update(reviewed=True)
            messages.info(request, f"이 쪽의 태그 {n:,}개를 검수 완료로 표시했습니다.")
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
        r.counts_text = " · ".join(f"{k} {v:,}" if isinstance(v, int) else f"{k} {v}" for k, v in (r.counts or {}).items())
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
        "note": "여기서 고친 사업명·발주기관·수요기관·금액·최초 확인일은 공고를 다시 받아도 덮어쓰지 않습니다. "
                "묶음 키(재공고·변경공고를 같은 사업으로 묶는 기준)는 여기서 변경할 수 없습니다."})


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
        "delete_confirm": f"{r.req_id} 요구사항을 삭제할까요? 연결된 기능 태그도 함께 삭제됩니다."})


@staff_required
@require_POST
def requirement_delete(request, pk):
    r = get_object_or_404(Requirement, pk=pk)
    project_id, label = r.project_id, r.req_id
    r.delete()
    gaps.bump_version()
    messages.info(request, f"{label} 요구사항을 삭제했습니다.")
    return redirect("pipeline:project_detail", pk=project_id)


DONE = (StdRequirement.Status.REVIEWED, StdRequirement.Status.HIDDEN)   # 사람이 본 것


@staff_required
def std_reqs(request):
    """표준 요구사항 사전 목록: 분야마다 기관 수 많은 순 상위 stdreq.REVIEW_TOP 개와 동향 요구사항이 '검토 대상' (진행률 표시)"""
    field = request.GET.get("field", "")
    status = request.GET.get("status") if request.GET.get("status") in StdRequirement.Status.values else ""
    q = (request.GET.get("q") or "").strip()[:100]
    only = request.GET.get("only") == "target"
    todo = request.GET.get("todo") == "1"   # 아직 사람이 안 본 것 (자동 생성·Claude 정리)
    targets = stdreq.review_targets()
    qs = StdRequirement.objects.all().order_by("-n_orgs", "name")
    if field:
        qs = qs.filter(field=field)
    if status:
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(key__icontains=q))
    if only:
        qs = qs.filter(pk__in=targets)
    if todo:
        qs = qs.exclude(status__in=DONE)
    done = StdRequirement.objects.filter(pk__in=targets, status__in=DONE).count()
    page = listing.paginate(request, qs, listing.per_page(request, 50))
    fields = list(StdRequirement.objects.values_list("field", flat=True).distinct().order_by("field"))
    return render(request, "pipeline/std_reqs.html", {
        "page": page, "field": field, "fields": fields, "status": status, "statuses": StdRequirement.Status.choices,
        "q": q, "only": only, "todo": todo, "targets": targets, "n_targets": len(targets), "per_field": stdreq.REVIEW_TOP, "n_done": done, "tab": "std",
        "back": request.GET.urlencode()})


@staff_required
def std_req_edit(request, pk):
    """표준 요구사항 하나 검토: 이름·정의·산출물·공통/선택 항목을 고치고 '검토 완료'(다시 만들어도 글을 바꾸지 않음)·
    '쓰지 않음'(마법사·자동 완성에 안 나옴)·'자동으로 되돌리기'(다음 build_std_reqs 때 다시 만듦)"""
    e = get_object_or_404(StdRequirement, pk=pk)
    back = request.POST.get("back") if request.method == "POST" else request.GET.get("back", "")
    if request.method == "POST":
        action = request.POST.get("action")
        go_next = action == "review_next"
        action = "review" if go_next else action
        name = (request.POST.get("name") or "").strip()
        if action == "reset":
            e.status, e.reviewed_by, e.reviewed_at = StdRequirement.Status.AUTO, None, None
            e.save()
            messages.info(request, f"'{e.name}' 을(를) 자동 생성으로 되돌렸습니다. 다음 사전 만들기 때 글이 다시 만들어집니다.")
        elif action in ("review", "hide") and (not name or len(name) > 200):
            messages.error(request, "요구사항 명칭은 1~200자로 적어 주세요.")
            return redirect(request.path + (f"?back={quote(back)}" if back else ""))
        elif action in ("review", "hide"):
            items = stdreq.parse_items(request.POST.get("common", ""), request.POST.get("optional", ""), e.items)
            if action == "review" and not items:
                messages.error(request, "세부 항목이 하나도 없습니다. 쓰지 않을 요구사항이면 '쓰지 않음'을 누르세요.")
                return redirect(request.path + (f"?back={quote(back)}" if back else ""))
            e.name, e.items = name, items
            e.definition = (request.POST.get("definition") or "").strip()[:500]
            e.outputs = [o.strip() for o in (request.POST.get("outputs") or "").split(",") if o.strip()][:20]
            e.status = StdRequirement.Status.REVIEWED if action == "review" else StdRequirement.Status.HIDDEN
            e.reviewed_by, e.reviewed_at = request.user, timezone.now()
            e.save()
            messages.info(request, f"'{e.name}' 을(를) {e.get_status_display()}(으)로 저장했습니다.")
        else:
            messages.error(request, "알 수 없는 동작입니다.")
            return redirect(request.path)
        if go_next:   # 다음 검토 대상으로 (기관 수 많은 순, 아직 자동 생성인 것)
            nxt = (StdRequirement.objects.filter(pk__in=stdreq.review_targets()).exclude(status__in=DONE)
                   .order_by("-n_orgs", "name").first())
            if nxt and go_next:
                return redirect(reverse("pipeline:std_req_edit", args=[nxt.pk]) + (f"?back={quote(back)}" if back else ""))
        return redirect(reverse("pipeline:std_reqs") + (f"?{back}" if back else ""))
    return render(request, "pipeline/std_req_edit.html", {
        "e": e, "tab": "std", "back": back, "target": e.pk in stdreq.review_targets(),
        "common_text": stdreq.items_text(e, True), "optional_text": stdreq.items_text(e, False),
        "trend": [(stdreq.label(h), round(v * 100)) for h, v in (e.trend or {}).items()]})
