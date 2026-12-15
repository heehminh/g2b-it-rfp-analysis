"""
직원용 화면 (로그인 필요)

- 검색: 요구사항 / 제안요청서 원문
- 사업 목록·상세, 문서 원문 보기
- 제안요청서 직접 등록 (수집되지 않은 RFP 올리기)
- 초안 작성 도우미
"""
import io
import json
import re
from pathlib import Path
import time
from types import SimpleNamespace
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import PasswordChangeView
from django.db import IntegrityError, transaction
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.db.models import Count, F, Max, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_POST

from . import (collab, coverage, drafting, gaps, hotterms, infopick, listing, reqparams, rfpdoc, skeleton, stdreq, store,
               style, wizard)
from .classify.rules import OTHER as OTHER_FIELD
from .forms import (META_FIELDS, DraftForm, DraftItemForm, ProfileForm, SearchForm, SignupForm, UploadForm,
                    WizardCriteriaForm, WizardInfoForm, WizardTemplateForm, WizardTypeForm)
from .models import (Document, Draft, DraftItem, DraftMember, DraftRole, Notice, Project, ReqCategory,
                     Requirement, Run)
from .models import CHECK_ASSIST, Assist


def _terms(q: str) -> list[str]:
    return [t for t in re.split(r"\s+", q or "") if t][:5]


def highlight(text: str, terms: list[str]) -> str:
    out = escape(text or "")
    for t in terms:
        out = re.sub(re.escape(escape(t)), lambda m: f"<mark>{m.group(0)}</mark>", out)
    return mark_safe(out)


def snippet(text: str, terms: list[str], width: int = 90) -> str:
    text = text or ""
    pos = min((i for i in (text.find(t) for t in terms) if i >= 0), default=0)
    start = max(pos - width, 0)
    part = re.sub(r"\s+", " ", text[start:pos + width * 2])
    return highlight(("…" if start else "") + part + "…", terms)


@login_required
def trends(request):
    """업계 동향 용어가 나온 제안요청서"""
    from .models import HotTerm
    res = [dict(r, projects=r["projects"][:10]) for r in hotterms.find_in_rfps_cached()]   # 캐시 안의 목록은 건드리지 않음
    n_terms = HotTerm.objects.exclude(status=HotTerm.Status.IGNORED).count()
    from . import newstrend
    try:
        wk = newstrend.week_cached()
    except Exception:                      # 뜨는 용어는 덤: 실패해도 화면은 그대로
        wk = None
    return render(request, "pipeline/trends.html", {"results": res, "n_terms": n_terms, "wk": wk,
                  "wk_rise": newstrend.WEEK_RISE, "updated": HotTerm.objects.aggregate(m=Max("updated"))["m"]})


# ---------------------------------------------------------------- 가입 신청

def signup(request):
    """가입 신청 → 비활성 계정. 관리자가 '가입 승인' 화면에서 승인해야 로그인 가능. 이름은 필수, 부서는 선택"""
    if request.user.is_authenticated:
        return redirect("pipeline:home")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        user.is_active = False
        user.save()
        form.save_department(user)
        return render(request, "registration/signup_done.html", {"username": user.username})
    return render(request, "registration/signup.html", {"form": form})


# ---------------------------------------------------------------- 홈·검색

def relevant_projects(qs=None):
    """우리가 보는 분야(ERP·경영지원·업무포털·정보계·정보시스템 구축)의 사업만.
    분야가 '기타'로 분류된 사업은 뺌. 아직 분류 전(직접 등록 등)인 사업은 보이게 둠."""
    qs = Project.objects.all() if qs is None else qs
    return qs.exclude(rule_version__gt="", field=OTHER_FIELD)


def tour(request):
    """로그인 없이 보는 기능 소개. 실제 데이터는 하나도 쓰지 않고 가상의 예시만 보여 준다."""
    return render(request, "pipeline/tour.html")


@login_required
def home(request):
    ctx = {
        "counts": {
            "사업": relevant_projects().count(), "공고": Notice.objects.count(),
            "문서": Document.objects.count(), "요구사항": Requirement.objects.count(),
        },
        "recent": relevant_projects().order_by("-first_seen")[:8],
        "my_drafts": collab.visible_drafts(request.user)[:5],
        "pending": get_user_model().objects.filter(PENDING).count() if request.user.is_staff else 0,
        "daily": Run.objects.filter(kind="daily").first(),
    }
    ctx["daily_new"] = (ctx["daily"].counts or {}).get("나라장터 새 공고") if ctx["daily"] else None
    return render(request, "pipeline/home.html", ctx)


REQ_SORTS = {"first_seen": "project__first_seen", "req_id": "req_id", "name": "name", "project": "project__name"}
TEXT_SORTS = {"posted": "notice__posted", "project": "notice__project__name", "file": "file_name"}


@login_required
def search(request):
    form = SearchForm(request.GET or None)
    q = mode = category = ""
    if form.is_valid():
        q, mode, category = form.cleaned_data["q"], form.cleaned_data["mode"] or "req", form.cleaned_data["category"]
    terms = _terms(q)
    page = None
    sort = ""
    view = "req"  # 결과 표 종류: 키워드 없는 원문 검색은 요구사항 목록으로 대체됨
    if mode == "text" and terms:
        view = "text"
        docs = Document.objects.filter(duplicate_of__isnull=True).exclude(text="").select_related("notice__project")
        for t in terms:
            docs = docs.filter(text__contains=t)
        sort, order = listing.sort_order(request, TEXT_SORTS, "-posted")
        page = listing.paginate(request, docs.order_by(*order), listing.per_page(request, 20))
        for d in page:
            d.snip = snippet(d.text, terms)
            d.hits = sum(d.text.count(t) for t in terms)
    elif terms or category:
        reqs = Requirement.objects.select_related("project", "document__notice").defer("document__text")
        for t in terms:
            reqs = reqs.filter(Q(name__contains=t) | Q(definition__contains=t) | Q(detail__contains=t))
        if category:
            reqs = reqs.filter(req_id__istartswith=category)
        sort, order = listing.sort_order(request, REQ_SORTS, "-first_seen")
        page = listing.paginate(request, reqs.order_by(*order), listing.per_page(request, 20))
        for r in page:
            r.name_h = highlight(r.name, terms)
            r.def_h = highlight(r.definition, terms)
            r.snip = snippet(r.detail, terms) if terms else highlight(r.detail[:200], [])
    categories = (Requirement.objects.values("req_id").annotate(n=Count("id")).values_list("req_id", flat=True))
    cats = sorted({c[:3] for c in categories})
    return render(request, "pipeline/search.html", {
        "form": form, "q": q, "mode": mode, "category": category, "page": page, "cats": cats, "sort": sort, "view": view})


@login_required
def search_suggest(request):
    """요구사항 명칭 후보 (검색창 자동완성). 마지막 단어 기준이 아니라 입력 전체를 포함하는 명칭을 많이 나온 순으로"""
    q = request.GET.get("q", "").strip()
    if not q:
        return JsonResponse({"items": []})
    rows = (Requirement.objects.filter(name__contains=q)
            .values("name").annotate(n=Count("id")).order_by("-n", "name")[:10])
    return JsonResponse({"items": [{"name": r["name"], "n": r["n"]} for r in rows]})


PROJECT_SORTS = {"first_seen": "first_seen", "name": "name", "org": "demand_org", "amount": "amount",
                 "notices": "n_notices", "reqs": "n_reqs"}


@login_required
def project_list(request):
    q = request.GET.get("q", "").strip()
    has_reqs = request.GET.get("has_reqs", "1") != "0"   # 기본: 요구사항 있는 사업만 (체크를 풀면 has_reqs=0 이 넘어옴)
    show_all = request.GET.get("all") == "1"
    projects = Project.objects.all() if show_all else relevant_projects()
    for t in _terms(q):
        projects = projects.filter(Q(name__contains=t) | Q(org__contains=t) | Q(demand_org__contains=t))
    if has_reqs:
        projects = projects.filter(requirements__isnull=False).distinct()
    sort, order = listing.sort_order(request, PROJECT_SORTS, "-first_seen")
    # 사업이 수만 개라 공고·요구사항 수는 그 열로 정렬할 때만 전체를 세고, 아니면 이 페이지 것만 셈
    if sort.lstrip("-") == "notices":
        projects = projects.annotate(n_notices=Count("notices", distinct=True))
    elif sort.lstrip("-") == "reqs":
        projects = projects.annotate(n_reqs=Count("requirements", distinct=True))
    page = listing.paginate(request, projects.order_by(*order), listing.per_page(request, 50))
    ids = [p.pk for p in page]
    n_notices = dict(Notice.objects.filter(project_id__in=ids).values("project_id")
                     .annotate(c=Count("pk")).values_list("project_id", "c"))
    n_reqs = dict(Requirement.objects.filter(project_id__in=ids).values("project_id")
                  .annotate(c=Count("pk")).values_list("project_id", "c"))
    # 나라장터(코레일) 공고 원문 링크: 사업마다 링크가 있는 공고 중 가장 최근 것
    latest_url = {}
    for pid, url in (Notice.objects.filter(project_id__in=ids).exclude(detail_url="")
                     .order_by("posted", "pk").values_list("project_id", "detail_url")):
        latest_url[pid] = url
    for p in page:
        p.n_notices, p.n_reqs = n_notices.get(p.pk, 0), n_reqs.get(p.pk, 0)
        p.source_url = latest_url.get(p.pk, "")
    return render(request, "pipeline/project_list.html",
                  {"page": page, "q": q, "has_reqs": has_reqs, "show_all": show_all, "sort": sort})


@login_required
def project_detail(request, pk):
    p = get_object_or_404(Project, pk=pk)
    notices = p.notices.prefetch_related("documents").order_by("posted")
    reqs = list(p.requirements.order_by("document_id", "seq"))
    # 제안요청서마다 원래 양식(이름 칸 라벨, 글머리)으로 보여 줌
    formats = {}
    for doc_id, text in Document.objects.filter(pk__in={r.document_id for r in reqs}).values_list("pk", "text"):
        f = style.doc_format(text or "")
        formats[doc_id] = SimpleNamespace(name_label=f["name_label"] or "요구사항 명칭",
                                          bullet=f["bullet"] or "○", sub_bullet=f["sub_bullet"] or "-")
    labels = dict(ReqCategory.choices)
    # 요구사항이 나온 문서의 공고 원문 링크 (나라장터·코레일 공고 페이지)
    doc_url = dict(Document.objects.filter(pk__in={r.document_id for r in reqs}).values_list("pk", "notice__detail_url"))
    latest_url = next((n.detail_url for n in reversed(list(notices)) if n.detail_url), "")
    for r in reqs:
        r.notice_url = doc_url.get(r.document_id) or ""
        r.fmt = formats.get(r.document_id) or SimpleNamespace(name_label="요구사항 명칭", bullet="○", sub_bullet="-")
        r.blocks = drafting.detail_blocks(r.detail, r.fmt, max_items=1000)
        # 줄마다 (항목/하위) 구분: 긴 줄이 넘어가도 글머리 뒤에 맞춰 들여쓰기
        r.lines = [("sub" if i else "item", line.strip()) for b in r.blocks for i, line in enumerate(b.split("\n"))]
        code = (r.category or "").strip().upper()
        r.category_label = labels.get(code, r.category) if len(code) == 3 else r.category
    return render(request, "pipeline/project_detail.html", {"p": p, "notices": notices, "reqs": reqs, "notice_url": latest_url})


@login_required
def document_text(request, pk):
    d = get_object_or_404(Document.objects.select_related("notice__project"), pk=pk)
    terms = _terms(request.GET.get("q", ""))
    text = store.doc_text(d)
    if not text:
        raise Http404("텍스트가 없는 문서입니다")
    return render(request, "pipeline/document_text.html", {"d": d, "body": highlight(text, terms), "q": " ".join(terms)})


# ---------------------------------------------------------------- 직접 등록

@login_required
def upload(request):
    if request.method == "POST":
        form = UploadForm(request.POST, request.FILES)
        if form.is_valid():
            c = form.cleaned_data
            files = [(f.name, f.read()) for f in c["files"]]
            chosen = {x for x in c["rfp_files"].split("|") if x}
            # 선택이 없으면 파일명에 '제안요청서'가 들어간 파일을 제안요청서로
            rfp_names = chosen or {n for n, _ in files if "제안요청서" in n}
            with transaction.atomic():
                result = store.register_upload(
                    title=c["title"], org=c["org"], demand_org=c["demand_org"], posted=c["posted"],
                    amount=c["amount"], notice_no=c["notice_no"], source=c["source"],
                    detail_url=c["detail_url"], files=files, rfp_names=rfp_names, user=request.user)
            return render(request, "pipeline/upload_result.html", {"result": result, "rfp_names": rfp_names})
    else:
        form = UploadForm()
    return render(request, "pipeline/upload.html", {"form": form})


# ---------------------------------------------------------------- 회원 관리 (관리자만)

def staff_required(view):
    """로그인한 관리자(staff)만. 로그인 전이면 로그인 화면으로, 일반 사용자면 403"""
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied("관리자만 볼 수 있습니다.")
        return view(request, *args, **kwargs)
    return wrapper


# 가입 신청 후 아직 승인 전: 비활성 + 로그인한 적 없음 + 승인 기록 없음 (부서 정보 행이 없어도 승인 전으로 봄)
PENDING = Q(is_active=False, last_login__isnull=True, profile__approved_at__isnull=True)
# 승인된 뒤 막힌 계정: 로그인한 적 있거나 승인 기록이 있음 (승인만 받고 로그인 전에 정지한 경우 포함)
SUSPENDED = Q(is_active=False) & (Q(last_login__isnull=False) | Q(profile__approved_at__isnull=False))
MEMBER_STATUS = {"active": ("사용 중", Q(is_active=True)), "pending": ("승인 대기", PENDING),
                 "suspended": ("정지", SUSPENDED)}


def _approved_at(u):
    try:
        return u.profile.approved_at
    except ObjectDoesNotExist:   # 부서 정보 행이 없는 계정
        return None


def _status_of(u) -> str:
    if u.is_active:
        return "active"
    return "pending" if u.last_login is None and _approved_at(u) is None else "suspended"


def mark_approved(user) -> None:
    """승인된 계정으로 기록 (가입 승인, 정지할 때). 이미 기록돼 있으면 그대로"""
    from .models import Profile
    p, _ = Profile.objects.get_or_create(user=user)
    if p.approved_at is None:
        p.approved_at = timezone.now()
        p.save(update_fields=["approved_at"])


@staff_required
def member_approvals(request):
    """가입 신청 승인·반려"""
    User = get_user_model()
    if request.method == "POST":
        user = User.objects.filter(PENDING, pk=request.POST.get("user")).first()
        action = request.POST.get("action")
        if user is None:  # 이미 처리됐거나 승인 대기가 아닌 계정
            messages.error(request, "승인 대기 중인 신청을 찾지 못했습니다. 이미 처리되었을 수 있습니다.")
        elif action == "approve":
            with transaction.atomic():
                user.is_active = True
                user.save(update_fields=["is_active"])
                mark_approved(user)
            messages.info(request, f"{user.get_username()}님의 가입을 승인했습니다. 이제 로그인할 수 있습니다.")
        elif action == "reject":
            name = user.get_username()
            user.delete()  # 승인 전 계정이라 만든 초안이 없다. 지우면 같은 사번으로 다시 신청할 수 있다
            messages.info(request, f"{name}님의 가입 신청을 반려하고 삭제했습니다.")
        return redirect("pipeline:member_approvals")
    pending = User.objects.select_related("profile").filter(PENDING).order_by("date_joined")
    return render(request, "pipeline/member_approvals.html", {"pending": pending, "tab": "approvals"})


@staff_required
def members(request):
    """회원 조회: 사번·이름·부서·이메일 검색, 상태별 보기"""
    User = get_user_model()
    q = (request.GET.get("q") or "").strip()
    status = request.GET.get("status") if request.GET.get("status") in MEMBER_STATUS else ""
    qs = User.objects.select_related("profile").annotate(n_drafts=Count("drafts", distinct=True), n_shared=Count("shared_drafts", distinct=True))
    for term in q.split():
        qs = qs.filter(Q(username__icontains=term) | Q(first_name__icontains=term) | Q(email__icontains=term)
                       | Q(profile__department__icontains=term))
    if status:
        qs = qs.filter(MEMBER_STATUS[status][1])
    rows = list(qs.order_by("-date_joined"))
    for u in rows:
        u.status = _status_of(u)
        u.status_label = MEMBER_STATUS[u.status][0]
        u.kind = "최고 관리자" if u.is_superuser else ("관리자" if u.is_staff else "일반 사용자")
    counts = {k: User.objects.filter(cond).count() for k, (_, cond) in MEMBER_STATUS.items()}
    return render(request, "pipeline/members.html", {
        "rows": rows, "q": q, "status": status, "statuses": [(k, v[0]) for k, v in MEMBER_STATUS.items()],
        "counts": counts, "total": sum(counts.values()), "tab": "list"})


# ---------------------------------------------------------------- 마이페이지

@login_required
def mypage(request):
    """내 정보(이름·부서·이메일 수정), 비밀번호 변경으로 가는 길, 내가 쓴·공유받은 초안"""
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.info(request, "내 정보를 저장했습니다.")
        return redirect("pipeline:mypage")
    return render(request, "pipeline/mypage.html", {"form": form, "drafts": _my_drafts(request.user)})


class MyPasswordChangeView(PasswordChangeView):
    """비밀번호 변경 (바꾼 뒤에도 로그인 상태 유지)"""
    template_name = "pipeline/password_change.html"
    success_url = reverse_lazy("pipeline:mypage")

    def form_valid(self, form):
        messages.info(self.request, "비밀번호를 변경했습니다.")
        return super().form_valid(form)


# ---------------------------------------------------------------- 초안 작성

def _draft(request, pk, need=collab.VIEWER):
    """초안과 내 권한. 공유받지 않았으면 404, 권한이 모자라면 403"""
    return collab.access(request.user, pk, need)


def _collab_ctx(request, draft, role, item=None) -> dict:
    """공동 작성 표시줄(누가 보고 있는지·변경 알림)에 필요한 값"""
    return {"role": role, "can_edit": collab.RANK[role] >= collab.RANK[collab.EDITOR], "is_owner": role == collab.OWNER,
            "role_label": collab.ROLE_LABELS[role], "sig": collab.signature(draft),
            "shared": draft.members.exists()}


def _my_drafts(user) -> list[Draft]:
    """내가 쓴 초안 + 공유받은 초안 (작성자·내 권한·요구사항 수 포함)"""
    drafts = list(collab.visible_drafts(user).select_related("owner__profile").annotate(n=Count("items", distinct=True)))
    roles = collab.my_roles(user)
    for d in drafts:
        d.my_role = collab.ROLE_LABELS[collab.OWNER if d.owner_id == user.pk else roles.get(d.pk, collab.VIEWER)]
    return drafts


@login_required
def draft_list(request):
    return render(request, "pipeline/draft_list.html", {"drafts": _my_drafts(request.user),
                                                        "max_people": collab.max_participants()})


@login_required
def draft_edit(request, pk=None):
    draft = _draft(request, pk, collab.EDITOR)[0] if pk else None
    old_params = dict((draft.meta or {}).get("params") or {}) if draft else {}
    form = DraftForm(request.POST or None, instance=draft)
    if request.method == "POST" and form.is_valid():
        d = form.save(commit=False)
        if draft is None:  # 새로 만들 때만 작성자로 정함 (고치는 사람이 작성자를 가져가지 않게)
            d.owner = request.user
        d.save()
        if draft is not None:
            _refresh_skeleton_items(request, d, old_params, (d.meta or {}).get("params") or {})
        return redirect("pipeline:draft_detail", pk=d.pk)
    groups = []
    if draft is not None:
        # 고르기 칸: 모든 분류를 보여 줌 (초안은 분류를 고른 기록이 없음). 주제마다 이 초안에 그 골격 요구사항이 있는지
        groups = _param_groups(draft.system, draft.biz_type, list(PARAM_GROUP_LABELS), form, {"groups": []})
        names = set(draft.items.values_list("name", flat=True))
        for g in groups:
            for t in g["by_topic"]:
                t["in_draft"] = t["name"] in names
    return render(request, "pipeline/draft_form.html", {"form": form, "draft": draft, "param_groups": groups})


def _refresh_skeleton_items(request, draft, old: dict, new: dict):
    """초안 정보 수정에서 고르기 칸 값을 바꾸면, 값이 바뀐 주제의 필수 골격 요구사항을 새 값으로 다시 씀.
    예전 값으로 만든 문구 그대로인 것만 (사람이 고친 글은 덮어쓰지 않고 알림). 다시 쓴 것은 확인 전(노란색)으로.
    그 주제의 요구사항이 없으면 빠진 요구사항 화면에서 추가하라고 알림 (거기서 추가하면 새 값으로 들어감)"""
    changed = {reqparams.BY_KEY[k].topic for k in set(old) | set(new) if k in reqparams.BY_KEY and old.get(k) != new.get(k)}
    if not changed:
        return
    profile = style.get(draft.style_ref)
    redone, kept, missing = [], [], []
    for key in sorted(changed):
        topic = skeleton.TOPICS[key]
        items = list(draft.items.filter(name=topic.name))
        if not items:
            if any(reqparams.BY_KEY[k].topic == key for k in new):
                missing.append(topic.name)
            continue
        # 지금 문구뿐 아니라 예전 문구(2026-12-15 문구 검토 전에 만든 초안)도 고치지 않은 기본 문구로 봄 → 새 문구로 다시 씀
        before, after = skeleton.known_details(topic, profile, old), skeleton.detail(topic, profile, new)
        for it in items:
            if it.detail.strip() not in before:
                # 골격 문구를 사람이 고친 것만 알림 (같은 이름이라도 비슷한 사업에서 가져온 글은 골격이 아님 — 초안 점검이 다른 값을 알림)
                if it.assist in (Assist.SKELETON, Assist.MANUAL):
                    kept.append(it.name)
                continue
            it.detail, it.confirmed, it.last_editor = after, False, request.user
            status, _ = _commit_item(draft, it, it, it.rev)
            (redone if status == "ok" else kept).append(it.name)
    if redone:
        messages.info(request, "고른 값을 바꿔 다시 쓴 요구사항 (확인 전으로 표시): " + ", ".join(redone))
    if kept:
        messages.warning(request, "직접 고친 글이라 그대로 둔 요구사항 — 새 값에 맞게 직접 고쳐 주세요: " + ", ".join(kept))
    if missing:
        messages.info(request, "이 초안에 없는 요구사항이라 다시 쓰지 않았습니다. '빠진 요구사항'에서 필수 골격으로 추가하면 새 값으로 들어갑니다: "
                               + ", ".join(missing))


def _pool_matrix() -> list[tuple[str, list[int]]]:
    """마법사 1단계 표: 분야 × 사업유형별로 요구사항이 저장된 사업 수 (비교 대상이 얼마나 되는지)"""
    from .classify.rules import DRAFT_FIELDS
    counts = {}
    for fields, biz in Project.objects.filter(requirements__isnull=False).distinct().values_list("fields", "biz_type"):
        for f in fields or []:
            counts[(f, biz)] = counts.get((f, biz), 0) + 1
    return [(f, [counts.get((f, b), 0) for b in wizard.BIZ_TYPES]) for f in DRAFT_FIELDS]


WIZ_LABELS = [(1, "사업유형"), (2, "양식"), (3, "기본정보"), (4, "기준설정"), (5, "미리보기·내려받기")]


def _template_docs(q: str) -> list[Document]:
    """양식으로 고를 수 있는 제안요청서 (텍스트가 있고 같은 내용 중복이 아닌 것). q 가 없으면 우리 기관 것"""
    qs = (Document.objects.filter(kind=Document.Kind.RFP, duplicate_of__isnull=True).exclude(text="")
          .select_related("notice").order_by("-notice__posted", "-pk"))
    q = q or settings.OUR_ORG
    if q:
        qs = qs.filter(Q(notice__title__icontains=q) | Q(notice__org__icontains=q) | Q(notice__demand_org__icontains=q))
    return list(qs[:15])


def _upload_template(request, f) -> Document | None:
    """마법사에서 올린 제안요청서를 등록(검색에도 들어감)하고 그 문서를 돌려줌. 이미 있는 파일이면 그 문서"""
    data = f.read()
    ext = Path(f.name).suffix.lower()
    if ext not in settings.UPLOAD_EXTENSIONS or len(data) > settings.UPLOAD_MAX_MB * 1024 * 1024:
        messages.error(request, f"HWP·HWPX·PDF 파일({settings.UPLOAD_MAX_MB}MB 이하)만 올릴 수 있습니다.")
        return None
    from .docs.extract import head_text

    # 등록 이름은 원문의 '사 업 명 : …' (없으면 파일 이름). 같은 이름으로 사업 목록에 들어가고, 원문 유지 장의 옛 사업명을 바꿀 때도 씀
    title = Path(f.name).stem
    try:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ("x" + ext)
            path.write_bytes(data)
            title = rfpdoc.old_title(head_text(path) or "") or title   # 앞부분만 (전체 글은 등록에서 한 번 뽑음)
    except Exception:
        pass
    with transaction.atomic():
        res = store.register_upload(title=title[:300], org=settings.OUR_ORG or "", files=[(f.name, data)],
                                    rfp_names={f.name}, user=request.user)
    r = res["results"][0]
    d = r.get("existing") or r.get("document")
    if d is None or not store.doc_text(d):
        messages.error(request, f"{f.name}: 글을 꺼내지 못했습니다 ({r.get('status', '')}). 다른 파일이나 표준 양식을 골라 주세요.")
        return None
    if r.get("existing"):
        messages.info(request, f"{f.name}: 이미 등록된 파일이라 등록된 문서를 양식으로 씁니다.")
    return d


LAYOUT_WAIT = 30   # 초안 만들기에서 백그라운드 표 모양 글을 기다리는 최대 초


def _template_text(doc: Document) -> str:
    """양식 문서의 글: 표 모양을 살린 글이 있으면 그것(Word 에 원래 표로 나옴), 없으면 검색용 글(표가 '칸 | 칸' 줄)"""
    return store.layout_text(doc) or store.doc_text(doc)


def _old_names(doc: Document) -> list[list[str]]:
    """양식 문서의 옛 사업명·기관명 [[옛 값, title|org]] (초안의 사업명·발주기관으로 바꿀 것).
    원문의 '사 업 명 : …'을 먼저 (공고명은 앞뒤에 말이 붙어 원문과 다를 때가 많음)"""
    n = doc.notice
    names = [[rfpdoc.old_title(store.doc_text(doc)), "title"], [n.title, "title"],
             [n.project.name if n.project_id else "", "title"], [n.demand_org or n.org, "org"], [n.org, "org"]]
    return [x for x in names if (x[0] or "").strip()]


def _replaced_by(row: dict, force: set) -> bool:
    """마법사 후보가 성능·보안 조건으로 쓸 골격 주제와 같은 주제인지 (명칭으로)"""
    for key in force:
        t = skeleton.TOPICS[key]
        if row["category"] in t.search_cats() and t.pattern and t.matches(row["name"]):
            return True
    return False


PARAM_GROUP_LABELS = {"PER": "성능 조건", "SER": "보안 조건", "SIR": "연계 조건", "DAR": "데이터 이관 조건",
                      "TER": "테스트 조건", "PSR": "프로젝트 지원 조건", "QUR": "품질 조건"}


def _param_groups(system: str, biz: str, cats, f4, res) -> list[dict]:
    """4단계 고르기 칸: [{"code", "label", "rows": [{"param", "rows", "pick", "text"}], "by_topic": [...]}].
    by_topic: 골격 주제마다 {"name", "labels": [그 주제의 칸 이름], "replaces": [그 주제 칸을 정하면 대신 넣지 않을 체크된 후보]}
    — 분류 묶음 전체가 아니라 주제마다 (교육 칸만 정하면 하자보수 후보는 그대로 들어가므로)"""
    groups = {}
    on_rows = [r for _, _, rows in res["groups"] for r in rows if r.get("on")]
    for row in reqparams.choices(system, biz, cats):
        p = row["param"]
        # 묶이지 않은 폼은 initial (초안 정보 수정: 저장된 값, 마법사: 비어 있음)
        row["text"] = f4[f"param_{p.key}_text"].value() or ""
        if p.multi:
            row["picks"] = list(f4[f"param_{p.key}"].value() or [])
            # 목록에 없는 값 (데이터가 바뀜) → '그 밖에' 칸으로
            extra = [x for x in row["picks"] if x not in {v for v, _ in row["rows"]}]
            if extra:
                row["text"] = ", ".join([*extra, *([row["text"]] if row["text"] else [])])
        row["pick"] = "" if p.multi else (f4[f"param_{p.key}"].value() or "")
        if row["pick"] and row["pick"] != reqparams.CUSTOM and row["pick"] not in {v for v, _ in row["rows"]}:
            row["text"], row["pick"] = row["pick"], reqparams.CUSTOM   # 목록에 없는 값 (데이터가 바뀜) → 직접입력으로
        g = groups.setdefault(p.category, {"code": p.category, "label": PARAM_GROUP_LABELS[p.category], "rows": [],
                                           "topics": {}})
        g["rows"].append(row)
        g["topics"].setdefault(p.topic, []).append(p.label)
    for g in groups.values():
        g["by_topic"] = [{"key": k, "name": skeleton.TOPICS[k].name, "labels": labels,
                          "replaces": [r["name"] for r in on_rows if _replaced_by(r, {k})]}
                         for k, labels in g["topics"].items()]
    return list(groups.values())


def _info_choices(system: str, biz: str, f3) -> dict:
    """3단계 짧은 칸의 후보 라디오: {칸 이름: {"rows": [(값, 설명)...], "pick": 지금 고른 값}}.
    처음 열 때는 '직접입력'. 후보가 없는 칸은 빠짐 (그냥 입력 칸)"""
    found = infopick.choices(system, biz)
    out = {}
    for name in WizardInfoForm.PICKED:
        rows = found.get(name) or []
        if not rows:
            continue
        pick = (f3[f"{name}_pick"].value() or "") if f3.is_bound else ""
        if pick not in {v for v, _ in rows}:
            pick = infopick.CUSTOM
        out[name] = {"rows": rows, "pick": pick}
    return out


@login_required
def draft_wizard(request):
    """초안 만들기 마법사. 단계마다 POST 로 앞 단계 값을 숨은 칸으로 들고 다니고, 마지막 '초안 만들기'에서만 초안을 저장
    (중간에 그만두어도 빈 초안이 남지 않음. 양식으로 올린 파일만은 올릴 때 제안요청서로 등록됨).
    go: 가려는 단계 1~4 또는 create"""
    post = request.POST.copy() if request.method == "POST" else {}
    seen = {k for k in ("1", "2", "3", "4") if post.get(f"seen{k}")}
    if "2" in seen and post.get("source") == "upload" and request.FILES.get("file"):
        d = _upload_template(request, request.FILES["file"])
        if d is not None:
            post["doc"] = str(d.pk)
    f1 = WizardTypeForm(post if "1" in seen else None)
    f2 = WizardTemplateForm(post if "2" in seen else None)
    f3 = WizardInfoForm(post if "3" in seen else None)
    biz = post.get("biz_type", "")
    f4 = WizardCriteriaForm(post if "4" in seen else None, initial={"cats": wizard.DEFAULT_CATS.get(biz, [])})
    go = post.get("go", "1")
    target = 5 if go == "create" else (int(go) if go in ("1", "2", "3", "4") else 1)
    step = target
    for k, f in ((1, f1), (2, f2), (3, f3), (4, f4)):
        if k < target and (str(k) not in seen or not f.is_valid()):
            step = k   # 앞 단계가 비었거나 틀렸으면 그 단계로
            break
    ctx = {"f1": f1, "f2": f2, "f3": f3, "f4": f4, "seen": seen, "criteria": wizard.CRITERIA,
           "biz_types": wizard.BIZ_TYPES, "min_biz": wizard.MIN_BIZ_POOL, "wiz_labels": WIZ_LABELS,
           "carry_sig": post.get("sig", ""), "carry_picks": post.getlist("pick") if post else [],
           "carry_trend": post.getlist("trend") if post else [],
           "carry_skel": post.getlist("skel") if post else [], "carry_skel_sig": post.get("skel_sig", ""),
           "std_kind": rfpdoc.template_kind(biz), "std_label": f"표준 양식({rfpdoc.TEMPLATE_LABELS[rfpdoc.template_kind(biz)]})",
           "std_source": rfpdoc.TEMPLATE_SOURCES[rfpdoc.template_kind(biz)],
           "kind_labels": rfpdoc.KIND_LABELS}
    if step == 1:
        ctx["matrix"] = _pool_matrix()
    if step == 2:
        docs = _template_docs((post.get("q") or "").strip())
        chosen = Document.objects.select_related("notice").filter(pk=post.get("doc") or 0).first()
        # 고른 문서가 지금 찾은 목록에 없으면 목록 맨 위에 체크된 채로 (숨은 칸으로 두면 새로 고른 것보다 앞설 수 있음)
        ctx["docs"] = ([chosen] if chosen and chosen not in docs else []) + docs
        ctx["chosen_doc"] = chosen
    if step >= 3:
        doc = f2.cleaned_data["document"]
        ctx["doc"] = doc
        # 미리보기도 실제로 만들 목차와 같게 (목차를 못 찾으면 표준 양식, 개요·요구사항 장이 없으면 넣음)
        # 올린 PDF 의 표 모양을 백그라운드로 만드는 중이면 '칸 | 칸' 경고 대신 '만드는 중' 안내
        ctx["layout_pending"] = bool(doc) and store.layout_pending(doc)
        ctx["flat_tables"] = bool(doc) and not ctx["layout_pending"] and not store.layout_text(doc)
        ctx["outline"], ctx["outline_note"] = (rfpdoc.from_document(_template_text(doc), biz) if doc
                                               else (rfpdoc.standard(biz), {}))
    if step == 3:
        ctx["info_choices"] = _info_choices(f1.cleaned_data["system"], f1.cleaned_data["biz_type"], f3)
    if step >= 4:
        system, biz = f1.cleaned_data["system"], f1.cleaned_data["biz_type"]
        f4.is_valid()
        cats = f4.cleaned_data.get("cats", []) if f4.is_bound else wizard.DEFAULT_CATS.get(biz, [])
        keywords = wizard.keywords_of(f4.cleaned_data.get("keywords", "") if f4.is_bound else "")
        title = f3.cleaned_data.get("title", "")
        scope_kw = []
        if not f4.is_bound:
            # 4단계를 처음 열 때: 사업 범위·목표에 적었는데 처음 체크된 후보에 없는 기능을 '꼭 넣을 기능'에 미리 넣음
            meta3 = {k: f3.cleaned_data.get(k, "") for k in ("scope", "goal")}
            scope_kw = wizard.scope_keywords(wizard.candidates(system, biz, cats, [], title=title), meta3)
            keywords = scope_kw[:wizard.MAX_KEYWORDS]
            f4.initial["keywords"] = ", ".join(keywords)
        sig = wizard.signature(system, biz, sorted(cats), keywords, title)
        res = wizard.candidates(system, biz, cats, keywords, title=title)
        picks = set(post.getlist("pick")) if post.get("sig") == sig else None   # 기준이 바뀌면 처음 체크 상태로
        for _, _, rows in res["groups"]:
            for r in rows:
                r["on"] = r["key"] in picks if picks is not None else r["checked"]
        chosen = [r for _, _, rows in res["groups"] for r in rows if r["on"]]
        # 최근 늘어나는 요구사항: 처음엔 체크하지 않음, 기준이 바뀌어도 고른 것은 그대로 (위 목록과 따로)
        trend = stdreq.trend_rows(system, exclude={r["std"] for _, _, rows in res["groups"] for r in rows if r.get("std")})
        trend_on = set(post.getlist("trend"))
        for t in trend:
            t["on"] = str(t["pk"]) in trend_on
        trend_picked = [t["pk"] for t in trend if t["on"]]
        # 필수 골격 중 후보에 없어 기본 문구로 넣을 것: 처음엔 모두 체크, 기준이 바뀌면 다시 모두 체크
        skel_keys = [t.key for t in res["skeleton"]]
        skel_sig = wizard.signature(sig, skel_keys)
        skel_on = set(post.getlist("skel")) if post.get("skel_sig") == skel_sig else set(skel_keys)
        skel_rows = [{"topic": t, "on": t.key in skel_on} for t in res["skeleton"]]
        skel_picked = [t.key for t in res["skeleton"] if t.key in skel_on]
        # 성능·보안 고르기 칸: 값을 하나라도 정한 주제는 기본 문구에 값을 넣어 꼭 넣고, 같은 주제의 후보는 대신 뺌
        params = f4.params(cats)
        param_groups = _param_groups(system, biz, cats, f4, res)
        force = reqparams.topics_of(params)
        replaced = [r for r in chosen if _replaced_by(r, force)]   # 만들 때만 뺌 (화면의 체크 수는 그대로)
        if step == 5:
            if picks is None:
                step = 4
                messages.info(request, "기준이 바뀌어 요구사항 목록을 다시 만들었습니다. 확인한 뒤 '초안 만들기'를 눌러 주세요.")
            elif not chosen and not res["missing"] and not trend_picked and not skel_picked and not force:
                step = 4
                messages.error(request, "넣을 요구사항을 하나 이상 골라 주세요.")
            else:
                d3 = f3.cleaned_data
                meta = {k: d3[k].strip() for k in META_FIELDS if (d3.get(k) or "").strip()}
                sections, note = rfpdoc.standard(biz), {}
                if doc:
                    # 표 모양을 아직 만드는 중이면 조금 기다림. 그래도 안 끝나면 표가 '칸 | 칸' 줄인 채로 만듦 (초안 화면에 경고)
                    if not store.wait_layout(doc, LAYOUT_WAIT):
                        messages.warning(request, "양식 PDF 의 표 모양을 아직 만드는 중이라 원문 유지 장의 표가 '칸 | 칸' 줄로 들어갔습니다. "
                                                  "표 모양이 필요하면 1~2분 뒤 마법사로 다시 만들어 주세요.")
                    sections, note = rfpdoc.from_document(_template_text(doc), biz)
                draft = wizard.create_draft(request.user, {
                    "title": d3["title"], "system": system, "biz_type": biz, "style_ref": d3["style_ref"] or "",
                    "meta": meta, "template": doc, "sections": sections, "old_names": _old_names(doc) if doc else [],
                    "memo": f"초안 만들기 마법사로 만듦: {res['pool_n']}개 비슷한 사업에 많이 나오는 요구사항에서 골랐습니다.",
                }, [r for r in chosen if r not in replaced], res["missing"], trend=trend_picked, skeleton_keys=skel_picked, params=params)
                messages.info(request, f"요구사항 {draft.items.count()}개로 초안을 만들었습니다. 내용을 확인하고 고쳐 주세요.")
                if replaced:
                    messages.info(request, "성능·보안 조건에서 정한 값으로 쓰려고 같은 주제의 후보는 넣지 않았습니다: "
                                           + ", ".join(r["name"] for r in replaced))
                if note.get("fallback"):
                    messages.warning(request, "양식 문서에서 목차를 찾지 못해 표준 양식을 썼습니다.")
                n_spots = len(_name_spots(draft))
                if n_spots:
                    messages.info(request, f"원문 유지 장에 옛 사업명·기관명이 {n_spots}곳 있습니다. 한 곳씩 보며 바꿔 주세요.")
                    return redirect("pipeline:draft_names", pk=draft.pk)
                return redirect("pipeline:draft_detail", pk=draft.pk)
        ctx.update(res=res, sig=sig, n_chosen=len(chosen) + len(trend_picked) + len(skel_picked), cats=cats, keywords=keywords,
                   skel_rows=skel_rows, skel_sig=skel_sig, categories=dict(ReqCategory.choices), param_groups=param_groups,
                   scope_kw=scope_kw[:wizard.MAX_KEYWORDS], scope_kw_more=scope_kw[wizard.MAX_KEYWORDS:],
                   n_must=sum(bool(r.get("must")) for _, _, rows in res["groups"] for r in rows),
                   trend=trend, news_terms=stdreq.news_candidates(),
                   n_std=sum(bool(r.get("std")) for _, _, rows in res["groups"] for r in rows),
                   n_rows=sum(len(rows) for _, _, rows in res["groups"]),
                   biz_type=biz, system=system)
    ctx["step"] = step
    return render(request, "pipeline/draft_wizard.html", ctx)


def _rename_pairs(draft, orgs: list[str] | None = None) -> list[tuple[str, str]]:
    """초안의 원문 유지 장에서 바꿀 (옛 값, 새 값): 양식 문서의 옛 사업명·기관명 → 초안의 사업명·발주기관,
    다른 기관 이름 → 우리 기관. 초안의 사업명·발주기관을 고치면 새 값도 따라 바뀜"""
    if not draft.sections:
        return []
    ours = ((draft.meta or {}).get("org") or "").strip()
    new = {"title": draft.title, "org": ours}
    pairs = [(old, new.get(role, "")) for old, role in draft.old_names or []]
    if ours:
        pairs += [(n, ours) for n in (orgs if orgs is not None else drafting._org_names()) if n not in ours]
    return rfpdoc.rename_pairs(pairs)


def _name_spots(draft, orgs: list[str] | None = None) -> list[dict]:
    return rfpdoc.name_spots(draft.sections or [], _rename_pairs(draft, orgs), draft.name_skips)


@login_required
def draft_names(request, pk):
    """원문 유지 장의 옛 사업명·기관명을 한 곳씩 보며 바꾸기. 늘 남은 곳 중 첫 곳을 보여 주고
    '바꾸기'(새 값은 고칠 수 있음)·'건너뛰기'를 누를 때마다 저장하고 다음 곳으로"""
    draft, role = _draft(request, pk, collab.EDITOR)
    if request.method == "POST":
        action = request.POST.get("action", "")
        with transaction.atomic():
            draft = Draft.objects.select_for_update().get(pk=draft.pk)
            pairs = _rename_pairs(draft)
            spots = rfpdoc.name_spots(draft.sections or [], pairs, draft.name_skips)
            new = " ".join((request.POST.get("new") or "").split())   # 줄바꿈이 들어가면 줄 번호(주소)가 어긋남
            try:
                key = json.loads(request.POST.get("key") or "null")
            except ValueError:
                key = None
            spot = next((sp for sp in spots if sp["key"] == key), None)
            if action == "unkeep":   # '바꾸지 않기' 한 이름을 다시 보기
                name = request.POST.get("name", "")
                draft.name_skips = [k for k in draft.name_skips if k != name]
                draft.save(update_fields=["name_skips", "updated"])
            elif action == "reset":
                draft.name_skips = []
                draft.save(update_fields=["name_skips", "updated"])
            elif action == "all" and spot:
                new, n = new or spot["new"], 0
                for _ in range(len(spots)):
                    sp = next((x for x in rfpdoc.name_spots(draft.sections, pairs, draft.name_skips)
                               if x["old"] == spot["old"]), None)
                    if sp is None or not rfpdoc.replace_spot(draft.sections, sp["key"], new):
                        break
                    draft.name_skips = rfpdoc.after_replace(draft.name_skips, sp["key"], new, pairs)
                    n += 1
                draft.save(update_fields=["sections", "name_skips", "updated"])
                messages.info(request, f"'{spot['old']}'을(를) '{new}'(으)로 {n}곳 바꿨습니다.")
            elif spot is None:
                messages.warning(request, "그 사이 글이 바뀌어 다시 찾았습니다. 지금 보이는 곳을 확인해 주세요.")
            elif action == "replace":
                new = new or spot["new"]
                rfpdoc.replace_spot(draft.sections, spot["key"], new)
                draft.name_skips = rfpdoc.after_replace(draft.name_skips, spot["key"], new, pairs)
                draft.save(update_fields=["sections", "name_skips", "updated"])
            elif action == "skip":
                draft.name_skips = [*draft.name_skips, spot["key"]]
                draft.save(update_fields=["name_skips", "updated"])
            elif action == "keep":   # 이 이름은 어디서든 바꾸지 않음 (앞으로 새로 나오는 곳도)
                draft.name_skips = [*draft.name_skips, spot["old"]]
                draft.save(update_fields=["name_skips", "updated"])
                messages.info(request, f"'{spot['old']}'은(는) 바꾸지 않습니다.")
        return redirect("pipeline:draft_names", pk=draft.pk)
    pairs = _rename_pairs(draft)
    spots = rfpdoc.name_spots(draft.sections or [], pairs, draft.name_skips)
    every = rfpdoc.name_spots(draft.sections or [], pairs)   # 건너뛴 곳까지
    left = {}
    for sp in spots:
        left[sp["old"]] = left.get(sp["old"], 0) + 1
    cur = spots[0] if spots else None
    kept = [k for k in draft.name_skips if isinstance(k, str)]
    n_skipped = len(every) - len(spots)
    return render(request, "pipeline/draft_names.html", {
        "draft": draft, "spot": cur, "key": json.dumps(cur["key"], ensure_ascii=False) if cur else "",
        "n_left": len(spots), "n_skipped": n_skipped, "same_left": left.get(cur["old"], 0) if cur else 0,
        "kept": [(k, sum(1 for sp in every if sp["old"] == k)) for k in kept],
        "left": sorted(left.items(), key=lambda kv: -kv[1]), **_collab_ctx(request, draft, role)})


@login_required
def draft_detail(request, pk):
    draft, role = _draft(request, pk)
    profile = style.get(draft.style_ref)
    items = draft.ordered_items()
    orgs = drafting._org_names()
    for it in items:
        it.final = it.detail or it.suggested_detail
        it.warnings = drafting.lint(it, orgs, draft.biz_type, (draft.meta or {}).get("params"))
        it.display_id = profile.req_id(it.category, it.seq)
    duplicates = drafting.duplicate_warnings(items)
    scope_gaps = coverage.scope_gaps(draft, items)
    skel_missing = skeleton.missing(draft.biz_type, items)
    n_check = sum(it.needs_check for it in items)
    problems = [(it.display_id, it.name, it.problem) for it in items if it.problem]
    _, parts = rfpdoc.overview_parts(draft)
    ours = ((draft.meta or {}).get("org") or "").strip()
    spots = _name_spots(draft, orgs)
    spot_counts = {}
    for sp in spots:
        spot_counts[sp["old"]] = spot_counts.get(sp["old"], 0) + 1
    # 우리 기관을 안 넣었으면 다른 기관 이름을 바꿀 값이 없어 남은 것만 알림
    foreign = rfpdoc.other_orgs(draft.sections or [], orgs, ours) if draft.sections and not ours else {}
    return render(request, "pipeline/draft_detail.html", {
        "draft": draft, "items": items, "problems": problems, "profile": profile, "n_check": n_check,
        "duplicates": duplicates, "n_warned": sum(bool(it.warnings) for it in items), "scope_gaps": scope_gaps, "skel_missing": skel_missing,
        "check_assist": CHECK_ASSIST,
        "sections": rfpdoc.sections_of(draft), "kind_labels": rfpdoc.KIND_LABELS,
        "empty_parts": [t for t, text, _ in parts if not text],
        "foreign_orgs": sorted(foreign.items(), key=lambda kv: -kv[1])[:8],
        "n_spots": len(spots), "spot_counts": sorted(spot_counts.items(), key=lambda kv: -kv[1])[:8],
        # 원문 유지 장이 있는데 표 모양 글이 없으면(원본이 지워진 예전 문서·PDF) 표가 '칸 | 칸' 줄로 나감
        "flat_tables": any(s["kind"] == "keep" for s in draft.sections or [])
                       and not any("[[표]]" in (s.get("body") or "") for s in draft.sections or []),
        **_collab_ctx(request, draft, role)})


# 폼에서 같이 쓰는 사람과 맞춰 볼 칸 (충돌 화면에 보여 줌)
CONFLICT_FIELDS = ["category", "name", "definition", "users", "integrations", "output", "problem", "actions",
                   "constraints", "detail"]


def _conflict_rows(form, current: DraftItem) -> list[tuple[str, str, str]]:
    rows = []
    for name in CONFLICT_FIELDS:
        if name not in form.fields:
            continue
        mine = str(form.cleaned_data.get(name) or "")
        theirs = str(getattr(current, name) or "")
        if mine.strip() != theirs.strip():
            rows.append((form.fields[name].label or name, theirs, mine))
    return rows


def _next_seq(draft, category, exclude_pk=None) -> int:
    last = draft.items.filter(category=category).exclude(pk=exclude_pk).aggregate(m=Max("seq"))["m"] or 0
    return last + 1


def _commit_item(draft, it, existing, base_rev) -> tuple[str, DraftItem | None]:
    """요구사항을 저장한다. 결과: ("ok", None) · ("conflict", 지금 DB의 항목) · ("deleted", None)
    - 이미 있던 항목은 '내가 열었을 때의 수정 번호'가 아직 같을 때만 저장한다(먼저 저장한 사람이 있으면 충돌).
    - 번호(seq)는 저장 직전에 정하므로 두 사람이 동시에 같은 분류에 추가하면 부딪힐 수 있어, 부딪히면 다시 정한다."""
    renumber = not it.seq or (existing is not None and existing.category != it.category)
    for _ in range(5):
        try:
            with transaction.atomic():
                if renumber:
                    it.seq = _next_seq(draft, it.category, it.pk)
                if existing is not None:
                    won = DraftItem.objects.filter(pk=it.pk, draft=draft, rev=base_rev).update(rev=F("rev") + 1)
                    if not won:
                        cur = DraftItem.objects.filter(pk=it.pk, draft=draft).select_related("last_editor").first()
                        return ("conflict", cur) if cur else ("deleted", None)
                    it.rev = base_rev + 1
                it.save()
            return "ok", None
        except IntegrityError:
            renumber = True  # 다른 사람이 같은 번호를 먼저 썼음 → 번호를 다시 정해 재시도
    raise IntegrityError("요구사항 번호를 정하지 못했습니다.")


@login_required
def item_edit(request, pk, item_pk=None):
    draft, role = _draft(request, pk, collab.EDITOR)
    item = DraftItem.objects.filter(pk=item_pk, draft=draft).first() if item_pk else None
    if item_pk and item is None and request.method != "POST":
        raise Http404("요구사항이 없습니다.")
    # 고치는 동안 다른 사람이 지움: 저장하지 않고 입력한 글을 살려 보여 주고, 새 요구사항으로 저장할지 묻는다
    deleted = deleted_at_start = bool(item_pk and item is None)
    # 폼 검증이 instance 값을 바꾸므로 원래 값을 먼저 보관
    orig_category = item.category if item else None
    previous_suggestion = item.suggested_detail if item else ""
    loaded_rev = item.rev if item else 0
    try:
        base_rev = int(request.POST.get("base_rev", loaded_rev))
    except ValueError:
        base_rev = loaded_rev
    profile = style.get(draft.style_ref)
    initial = {}
    if not item and request.method == "GET":  # 누락 점검에서 '추가'로 넘어온 경우 명칭·분류를 미리 채움
        if request.GET.get("name"):
            initial["name"] = request.GET["name"][:200]
        if request.GET.get("category") in ReqCategory.values:
            initial["category"] = request.GET["category"]
    form = DraftItemForm(request.POST or None, instance=item, initial=initial)
    form.fields["name"].label = profile.name_label  # 문체 기준의 항목 이름 라벨
    untouched = []
    conflict = None
    if request.method == "POST" and not deleted_at_start and form.is_valid():
        existing = DraftItem(pk=item.pk, category=orig_category) if item else None  # 폼이 바꾸기 전 분류만 필요
        it = form.save(commit=False)
        it.draft = draft
        if not item:
            it.seq = None  # 새 항목의 번호는 저장 직전에 정한다
        it.suggested_detail, untouched = drafting.suggest_detail(it, profile)
        # 사람이 고치지 않았으면(비었거나 이전 제안 그대로) 새 제안을 최종으로
        if not it.detail.strip() or it.detail.strip() == previous_suggestion.strip():
            it.detail = it.suggested_detail
        if not it.definition:
            it.definition = drafting.default_definition(it, profile)
        if not it.output:
            it.output = drafting.DEFAULT_OUTPUT.get(it.category, "")
        # 화면에서 자동으로 채운 뒤 사람이 고치지 않은 칸은 최종 입력값으로 다시 계산
        auto = {f for f in request.POST.get("auto_fields", "").split(",") if f in ("definition", "output", "detail")}
        auto_kind = ""
        if auto:
            fill = drafting.autofill(it.category, it.name, it.actions, it.integrations, it.constraints, profile,
                                     field=draft.system)
            for f in auto:
                if fill[f]:
                    setattr(it, f, fill[f])
            if "detail" in auto and fill["detail"]:
                auto_kind = fill["source"]["kind"]
        # 세부내용 출처 (매핑·규칙 변환·AI·직접): AI 보조 비율을 재고, AI 문장이 든 항목에 확인 표시를 붙이기 위해
        it.assist = drafting.detail_source(it.detail, request.POST.get("assist", ""), auto_kind, it.suggested_detail)
        if auto_kind:   # 저장하면서 서버가 세부내용을 새로 채움 → 사람이 아직 못 본 글
            it.confirmed = False
        it.last_editor = request.user
        state, cur = _commit_item(draft, it, existing, base_rev)
        if state == "ok":
            if untouched:
                messages.info(request, "문장 규칙에 맞지 않아 그대로 둔 구절: " + " / ".join(untouched))
            if "continue" in request.POST:
                return redirect("pipeline:item_edit", pk=draft.pk, item_pk=it.pk)
            return redirect("pipeline:draft_detail", pk=draft.pk)
        # 저장하지 않음: 입력한 글은 폼에 그대로 두고, 다시 저장하면 덮어쓴다는 것을 알린다
        if state == "conflict":
            conflict = {"editor": collab.label(cur.last_editor) if cur.last_editor else "다른 사람",
                        "when": cur.updated, "rows": _conflict_rows(form, cur)}
            base_rev = cur.rev
        else:
            deleted = True
    rows = []
    if item and request.method == "GET":
        rows = drafting.convert((item.actions or "") + "\n" + (item.constraints or ""), profile, with_similar=True)
    ctx = {"form": form, "draft": draft, "item": item, "profile": profile, "rows": rows,
           "ai_on": settings.LLM_ENABLED,  # 켜져 있는지는 누를 때 확인 (화면을 열 때마다 Ollama 를 부르지 않음)
           "display_id": profile.req_id(item.category, item.seq) if item else "",
           "conflict": conflict, "deleted": deleted, "base_rev": base_rev,
           "item_pk": item.pk if item and not deleted else None}
    ctx.update(_collab_ctx(request, draft, role))
    return render(request, "pipeline/item_form.html", ctx, status=409 if (conflict or deleted) else 200)


@login_required
@require_POST
def autofill(request, pk):
    """필수값을 넣으면 나머지 칸 자동 완성 (저장하지 않음, JSON)"""
    draft = _draft(request, pk, collab.EDITOR)[0]
    g = request.POST.get
    category = g("category") if g("category") in ReqCategory.values else ReqCategory.SFR
    res = drafting.autofill(category, (g("name") or "").strip()[:200], g("actions") or "",
                            g("integrations") or "", g("constraints") or "", style.get(draft.style_ref),
                            field=draft.system)
    return JsonResponse(res)


AI_POLISH_MAX = 5  # 한 번에 다듬는 줄 수


@login_required
@require_POST
def ai_polish(request, pk):
    """'하고 싶은 것'·'제약 조건'의 줄마다 로컬 AI 로 제안요청서 문장을 씀 (저장하지 않음).
    여러 줄을 AI 한 번 호출로 쓰고(llm.write_many), 한 줄이 끝날 때마다 바로 보냄:
    응답은 한 줄에 JSON 하나 (application/x-ndjson) — {"meta"} → {"row"}… → {"done"} (도중 실패는 {"error"}).
    말투는 초안의 문체 기준 제안요청서를 따르고, 맞지 않으면 규칙 기반 문장을 돌려줌"""
    import json

    from django.http import StreamingHttpResponse

    from . import llm

    draft = _draft(request, pk, collab.EDITOR)[0]
    pairs = [p for f in ("actions", "constraints")  # 따로 나눔: 제약의 '- …' 줄이 기능의 하위 항목이 되지 않게
             for p in drafting.split_units_with_level(request.POST.get(f) or "") if p[0].strip()]
    units = [u for u, _ in pairs]
    if not units:
        return JsonResponse({"error": "'하고 싶은 것'이나 '제약 조건'에 문장을 먼저 적어 주세요."}, status=400)
    if not llm.available():
        return JsonResponse({"error": "로컬 AI(Ollama)가 꺼져 있습니다. Ollama 를 켠 뒤 다시 시도하세요."}, status=503)
    profile = style.get(draft.style_ref)
    todo = [u[:300] for u in units[:AI_POLISH_MAX]]
    levels = [lv for _, lv in pairs[:AI_POLISH_MAX]]

    def lines():
        t0 = time.time()
        yield json.dumps({"meta": {"n": len(todo), "originals": todo, "levels": levels, "bullet": profile.bullet,
                                   "sub_bullet": profile.sub_bullet, "style": profile.title,
                                   "skipped": max(0, len(units) - AI_POLISH_MAX), "model": settings.LLM_MODEL}},
                         ensure_ascii=False) + "\n"
        try:
            for row in llm.write_many(todo, profile):
                yield json.dumps({"row": row}, ensure_ascii=False) + "\n"
        except llm.OllamaError as e:
            yield json.dumps({"error": str(e)[:300]}, ensure_ascii=False) + "\n"
            return
        yield json.dumps({"done": {"seconds": round(time.time() - t0, 1)}}) + "\n"

    resp = StreamingHttpResponse(lines(), content_type="application/x-ndjson; charset=utf-8")
    resp["Cache-Control"] = "no-store"
    resp["X-Accel-Buffering"] = "no"
    return resp


@login_required
@require_POST
def item_confirm(request, pk, item_pk):
    """초안 화면에서 '확인함': 자동으로 채운 세부내용을 사람이 읽었음 (내려받은 파일의 노란 표시가 없어짐).
    수정 번호를 올려, 그 사이 편집 화면을 열어 둔 사람이 저장하면 충돌로 알 수 있게 함"""
    draft = _draft(request, pk, collab.EDITOR)[0]
    it = get_object_or_404(DraftItem, pk=item_pk, draft=draft)
    DraftItem.objects.filter(pk=it.pk).update(confirmed=request.POST.get("undo") != "1", rev=F("rev") + 1,
                                              last_editor=request.user)
    return redirect(reverse("pipeline:draft_detail", args=[draft.pk]) + f"#item-{it.pk}")


@login_required
@require_POST
def item_delete(request, pk, item_pk):
    draft = _draft(request, pk, collab.EDITOR)[0]
    get_object_or_404(DraftItem, pk=item_pk, draft=draft).delete()
    return redirect("pipeline:draft_detail", pk=draft.pk)


@login_required
def draft_live(request, pk):
    """화면이 몇 초마다 부르는 신호: 나를 '지금 보고 있음'으로 알리고, 다른 사람과 바뀐 내용을 돌려준다 (GET)"""
    draft, role = _draft(request, pk)
    try:
        item_pk = int(request.GET.get("item", ""))
    except ValueError:
        item_pk = None
    collab.beat(draft, request.user, item_pk)
    data = {"sig": collab.signature(draft), "role": role, "others": collab.others(draft, request.user)}
    if item_pk:
        it = draft.items.select_related("last_editor").filter(pk=item_pk).first()
        data["item"] = ({"deleted": True} if it is None else
                        {"rev": it.rev, "editor": collab.label(it.last_editor) if it.last_editor else ""})
    resp = JsonResponse(data)
    resp["Cache-Control"] = "no-store"
    return resp


@login_required
def draft_share(request, pk):
    """같이 쓸 사람 관리 (작성자만): 추가·권한 변경·빼기"""
    draft, role = _draft(request, pk, collab.OWNER)
    if request.method == "POST":
        action = request.POST.get("action", "")
        roles = {DraftRole.EDITOR.value, DraftRole.VIEWER.value}
        new_role = request.POST.get("role") if request.POST.get("role") in roles else DraftRole.EDITOR.value
        if action == "add":
            name = (request.POST.get("username") or "").strip()
            found = collab.find_candidates(name)
            user = found[0] if len(found) == 1 else None
            if not name:
                messages.error(request, "사번이나 이름을 입력해 주세요.")
            elif not found:
                messages.error(request, f"'{name}'에 맞는 승인된 계정이 없습니다.")
            elif user is None:
                who = ", ".join(collab.label(u) for u in found)
                messages.error(request, f"'{name}'에 맞는 사람이 여러 명입니다. 사번으로 다시 입력해 주세요: {who}")
            elif user.pk == draft.owner_id:
                messages.error(request, "작성자는 이미 이 초안에 참여하고 있습니다.")
            elif draft.members.filter(user=user).exists():
                messages.error(request, f"{collab.label(user)}님은 이미 추가되어 있습니다.")
            elif collab.seats_left(draft) <= 0:
                messages.error(request, f"작성자를 포함해 최대 {collab.max_participants()}명까지 공동으로 작성할 수 있습니다.")
            else:
                DraftMember.objects.create(draft=draft, user=user, role=new_role)
                messages.info(request, f"{collab.label(user)}님을 {DraftRole(new_role).label}(으)로 추가했습니다.")
        elif action in ("role", "remove"):
            m = draft.members.filter(pk=request.POST.get("member")).select_related("user").first()
            if m is None:
                messages.error(request, "대상을 찾지 못했습니다.")
            elif action == "role":
                m.role = new_role
                m.save(update_fields=["role"])
                messages.info(request, f"{m.user.get_username()}님의 권한을 {m.get_role_display()}(으)로 변경했습니다.")
            else:
                m.delete()
                messages.info(request, f"{m.user.get_username()}님을 뺐습니다.")
        return redirect("pipeline:draft_share", pk=draft.pk)
    return render(request, "pipeline/draft_share.html", {
        "draft": draft, "members": draft.members.select_related("user"), "seats_left": collab.seats_left(draft),
        "max_people": collab.max_participants(), "roles": DraftRole.choices})


@login_required
def draft_export(request, pk):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    from . import docx_export

    draft = _draft(request, pk)[0]
    profile = style.get(draft.style_ref)
    wb = Workbook()
    ws = wb.active
    ws.title = "요구사항 정의서"
    head = ["요구사항 분류", "고유번호", profile.name_label, "정의", "세부내용", "산출정보"]
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True)
    for it in draft.ordered_items():
        ws.append([it.get_category_display(), profile.req_id(it.category, it.seq), it.name, it.definition,
                   it.detail or it.suggested_detail, it.output])
        if it.needs_check:   # 확인 전 자동 작성 세부내용: 노란 칸
            ws.cell(ws.max_row, 5).fill = PatternFill("solid", fgColor=docx_export.CHECK_FILL)
    for col, w in zip("ABCDEF", (18, 10, 24, 30, 70, 30)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
            # openpyxl은 '='로 시작하는 글자를 수식으로 저장함. 공유받은 편집자가 넣은 =HYPERLINK(...) 등이
            # 내려받은 사람의 엑셀에서 실행되지 않도록 글자 칸으로 고정 (보이는 값은 그대로)
            if isinstance(c.value, str) and c.data_type == "f":
                c.data_type = "s"
    buf = io.BytesIO()
    wb.save(buf)
    name = quote(f"요구사항정의서_{draft.title}.xlsx")
    resp = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f"attachment; filename*=UTF-8''{name}"
    return resp


DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _word_or_pdf(request, draft, data: bytes, stem: str, fmt: str):
    """Word 파일 내용을 그대로, 또는 PDF 로 바꿔 내려받기. PDF 로 못 바꾸면 초안 화면에 이유를 보여 줌"""
    if fmt == "pdf":
        from . import pdf_export
        try:
            data = pdf_export.docx_to_pdf(data)
        except pdf_export.PdfUnavailable as e:
            messages.error(request, str(e))
            return redirect("pipeline:draft_detail", pk=draft.pk)
        ctype = "application/pdf"
    else:
        ctype, fmt = DOCX_TYPE, "docx"
    resp = HttpResponse(data, content_type=ctype)
    resp["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(f'{stem}_{draft.title}.{fmt}')}"
    return resp


@login_required
def draft_export_docx(request, pk, fmt="docx"):
    """요구사항 정의서 Word / PDF"""
    from . import docx_export

    draft = _draft(request, pk)[0]
    data = docx_export.requirements_docx(draft, draft.ordered_items(), style.get(draft.style_ref))
    return _word_or_pdf(request, draft, data, "요구사항정의서", fmt)


@login_required
def draft_export_rfp(request, pk, fmt="docx"):
    """제안요청서 전체 Word / PDF: 표지·목차·사업 개요(기본정보)·요구사항·양식의 나머지 장"""
    from . import docx_export

    draft = _draft(request, pk)[0]
    data, _ = docx_export.rfp_docx(draft, draft.ordered_items(), style.get(draft.style_ref),
                                   rfpdoc.sections_of(draft), timezone.localdate())
    return _word_or_pdf(request, draft, data, "제안요청서", fmt)


@login_required
def draft_gaps(request, pk):
    """초안에 없는 요구사항 점검 (비슷한 다른 사업에는 많이 있는 것)"""
    draft, role = _draft(request, pk, collab.EDITOR if request.method == "POST" else collab.VIEWER)
    if request.method == "POST":
        topic = skeleton.TOPICS.get(request.POST.get("skel", ""))
        if topic:
            # 필수 골격을 기본 문구로 추가 (확인 전 노란색)
            profile = style.get(draft.style_ref)
            it = DraftItem(draft=draft, category=topic.category, name=topic.name,
                           detail=skeleton.detail(topic, profile, (draft.meta or {}).get("params")),
                           assist=Assist.SKELETON, output=topic.output,
                           last_editor=request.user)
            it.definition = topic.definition or drafting.default_definition(it, profile)
            _commit_item(draft, it, None, 0)
            messages.info(request, f"'{topic.name}'을(를) 기본 문구로 추가했습니다. '[발주기관 확정 필요]' 값을 채우고 확인해 주세요.")
            return redirect("pipeline:draft_gaps", pk=draft.pk)
        key = request.POST.get("dismiss", "")
        if key and key not in draft.dismissed_gaps:
            draft.dismissed_gaps = [*draft.dismissed_gaps, key]
            draft.save(update_fields=["dismissed_gaps"])
        if request.POST.get("reset"):
            draft.dismissed_gaps = []
            draft.save(update_fields=["dismissed_gaps"])
        return redirect("pipeline:draft_gaps", pk=draft.pk)
    res = gaps.find_gaps(draft)
    scope_gaps = coverage.scope_gaps(draft)
    skel_missing = skeleton.missing(draft.biz_type, draft.items.all())
    # 관리·안전 같은 공통 항목이 위를 차지하지 않게 분류별로 나눠 보여 줌 (기본: 기능 요구사항)
    counts = {}
    for g in res["items"]:
        counts[g["category"]] = counts.get(g["category"], 0) + 1
    cat = request.GET.get("cat") if request.GET.get("cat") in counts else (
        "SFR" if "SFR" in counts else next(iter(counts), "SFR"))
    res["items"] = [g for g in res["items"] if g["category"] == cat][:gaps.MAX_ITEMS]
    tabs = [(c, label, counts[c]) for c, label in ReqCategory.choices if c in counts]
    return render(request, "pipeline/draft_gaps.html", {"draft": draft, "res": res, "cat": cat, "tabs": tabs,
                                                          "scope_gaps": scope_gaps, "skel_missing": skel_missing,
                                                          "categories": dict(ReqCategory.choices),
                                                          "can_edit": collab.RANK[role] >= collab.RANK[collab.EDITOR]})
