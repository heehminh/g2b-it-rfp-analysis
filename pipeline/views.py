"""
직원용 화면 (로그인 필요)

- 검색: 요구사항 / 제안요청서 원문
- 사업 목록·상세, 문서 원문 보기
- 제안요청서 직접 등록 (수집되지 않은 RFP 올리기)
- 초안 작성 도우미
"""
import io
import re
from types import SimpleNamespace
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Max, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.html import escape
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_POST

from . import drafting, listing, store, style
from .forms import ConvertForm, DraftForm, DraftItemForm, SearchForm, SignupForm, UploadForm
from .models import Document, Draft, DraftItem, Notice, Project, ReqCategory, Requirement, Run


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


# ---------------------------------------------------------------- 가입 신청

def signup(request):
    """가입 신청 → 비활성 계정. 관리자가 관리자 화면에서 '활성'을 켜야 로그인 가능"""
    if request.user.is_authenticated:
        return redirect("pipeline:home")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        user.is_active = False
        user.save()
        return render(request, "registration/signup_done.html", {"username": user.username})
    return render(request, "registration/signup.html", {"form": form})


# ---------------------------------------------------------------- 홈·검색

@login_required
def home(request):
    ctx = {
        "counts": {
            "사업": Project.objects.count(), "공고": Notice.objects.count(),
            "문서": Document.objects.count(), "요구사항": Requirement.objects.count(),
        },
        "recent": Project.objects.order_by("-first_seen")[:8],
        "my_drafts": Draft.objects.filter(owner=request.user)[:5],
        "pending": (get_user_model().objects.filter(is_active=False, last_login__isnull=True).count()
                    if request.user.is_staff else 0),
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
    if mode == "text" and terms:
        docs = Document.objects.filter(duplicate_of__isnull=True).exclude(text="").select_related("notice__project")
        for t in terms:
            docs = docs.filter(text__contains=t)
        sort, order = listing.sort_order(request, TEXT_SORTS, "-posted")
        page = listing.paginate(request, docs.order_by(*order), listing.per_page(request, 20))
        for d in page:
            d.snip = snippet(d.text, terms)
            d.hits = sum(d.text.count(t) for t in terms)
    elif terms or category:
        reqs = Requirement.objects.select_related("project", "document").defer("document__text")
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
        "form": form, "q": q, "mode": mode, "category": category, "page": page, "cats": cats, "sort": sort})


PROJECT_SORTS = {"first_seen": "first_seen", "name": "name", "org": "demand_org", "amount": "amount",
                 "notices": "n_notices", "reqs": "n_reqs"}


@login_required
def project_list(request):
    q = request.GET.get("q", "").strip()
    has_reqs = request.GET.get("has_reqs") == "1"
    projects = Project.objects.all()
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
    for p in page:
        p.n_notices, p.n_reqs = n_notices.get(p.pk, 0), n_reqs.get(p.pk, 0)
    return render(request, "pipeline/project_list.html",
                  {"page": page, "q": q, "has_reqs": has_reqs, "sort": sort})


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
    for r in reqs:
        r.fmt = formats.get(r.document_id) or SimpleNamespace(name_label="요구사항 명칭", bullet="○", sub_bullet="-")
        r.blocks = drafting.detail_blocks(r.detail, r.fmt, max_items=1000)
        # 줄마다 (항목/하위) 구분: 긴 줄이 넘어가도 글머리 뒤에 맞춰 들여쓰기
        r.lines = [("sub" if i else "item", line.strip()) for b in r.blocks for i, line in enumerate(b.split("\n"))]
        code = (r.category or "").strip().upper()
        r.category_label = labels.get(code, r.category) if len(code) == 3 else r.category
    return render(request, "pipeline/project_detail.html", {"p": p, "notices": notices, "reqs": reqs})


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


# ---------------------------------------------------------------- 말투 변환

@login_required
def convert(request):
    """평소 말투 → 참고 제안요청서 말투 + 비슷한 실제 문장 (저장하지 않음)"""
    form = ConvertForm(request.POST or None, initial={"style_ref": settings.STYLE_REF})
    rows, profile = [], None
    if request.method == "POST" and form.is_valid():
        profile = style.get(form.cleaned_data["style_ref"])
        rows = drafting.convert(form.cleaned_data["text"], profile, with_similar=True)
    return render(request, "pipeline/convert.html", {
        "form": form, "rows": rows, "profile": profile,
        "result": drafting.bulletize([r["sentence"] for r in rows], profile) if rows else ""})


# ---------------------------------------------------------------- 초안 작성

def _own_draft(request, pk) -> Draft:
    return get_object_or_404(Draft, pk=pk, owner=request.user)


@login_required
def draft_list(request):
    drafts = Draft.objects.filter(owner=request.user).annotate(n=Count("items"))
    return render(request, "pipeline/draft_list.html", {"drafts": drafts})


@login_required
def draft_edit(request, pk=None):
    draft = _own_draft(request, pk) if pk else None
    form = DraftForm(request.POST or None, instance=draft)
    if request.method == "POST" and form.is_valid():
        d = form.save(commit=False)
        d.owner = request.user
        d.save()
        return redirect("pipeline:draft_detail", pk=d.pk)
    return render(request, "pipeline/draft_form.html", {"form": form, "draft": draft})


@login_required
def draft_detail(request, pk):
    draft = _own_draft(request, pk)
    profile = style.get(draft.style_ref)
    items = list(draft.items.all())
    orgs = drafting._org_names()
    for it in items:
        it.final = it.detail or it.suggested_detail
        it.warnings = drafting.lint(it, orgs)
        it.display_id = profile.req_id(it.category, it.seq)
    problems = [(it.display_id, it.name, it.problem) for it in items if it.problem]
    return render(request, "pipeline/draft_detail.html", {
        "draft": draft, "items": items, "problems": problems, "profile": profile})


@login_required
def item_edit(request, pk, item_pk=None):
    draft = _own_draft(request, pk)
    item = get_object_or_404(DraftItem, pk=item_pk, draft=draft) if item_pk else None
    # 폼 검증이 instance 값을 바꾸므로 원래 값을 먼저 보관
    orig_category = item.category if item else None
    previous_suggestion = item.suggested_detail if item else ""
    profile = style.get(draft.style_ref)
    form = DraftItemForm(request.POST or None, instance=item)
    form.fields["name"].label = profile.name_label  # 문체 기준의 항목 이름 라벨
    untouched = []
    if request.method == "POST" and form.is_valid():
        it = form.save(commit=False)
        it.draft = draft
        if not it.seq or orig_category != it.category:
            last = draft.items.filter(category=it.category).exclude(pk=it.pk).aggregate(m=Max("seq"))["m"] or 0
            it.seq = last + 1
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
        if auto:
            fill = drafting.autofill(it.category, it.name, it.actions, it.integrations, it.constraints, profile)
            for f in auto:
                if fill[f]:
                    setattr(it, f, fill[f])
        it.save()
        if untouched:
            messages.info(request, "문장 규칙에 맞지 않아 그대로 둔 구절: " + " / ".join(untouched))
        if "continue" in request.POST:
            return redirect("pipeline:item_edit", pk=draft.pk, item_pk=it.pk)
        return redirect("pipeline:draft_detail", pk=draft.pk)
    rows = []
    if item and request.method == "GET":
        rows = drafting.convert((item.actions or "") + "\n" + (item.constraints or ""), profile, with_similar=True)
    return render(request, "pipeline/item_form.html", {
        "form": form, "draft": draft, "item": item, "profile": profile, "rows": rows,
        "display_id": profile.req_id(item.category, item.seq) if item else ""})


@login_required
@require_POST
def autofill(request, pk):
    """필수값을 넣으면 나머지 칸 자동 완성 (저장하지 않음, JSON)"""
    draft = _own_draft(request, pk)
    g = request.POST.get
    category = g("category") if g("category") in ReqCategory.values else ReqCategory.SFR
    res = drafting.autofill(category, (g("name") or "").strip()[:200], g("actions") or "",
                            g("integrations") or "", g("constraints") or "", style.get(draft.style_ref))
    return JsonResponse(res)


@login_required
@require_POST
def item_delete(request, pk, item_pk):
    draft = _own_draft(request, pk)
    get_object_or_404(DraftItem, pk=item_pk, draft=draft).delete()
    return redirect("pipeline:draft_detail", pk=draft.pk)


@login_required
def draft_export(request, pk):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    draft = _own_draft(request, pk)
    profile = style.get(draft.style_ref)
    wb = Workbook()
    ws = wb.active
    ws.title = "요구사항 정의서"
    head = ["요구사항 분류", "고유번호", profile.name_label, "정의", "세부내용", "산출정보"]
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True)
    for it in draft.items.all():
        ws.append([it.get_category_display(), profile.req_id(it.category, it.seq), it.name, it.definition,
                   it.detail or it.suggested_detail, it.output])
    for col, w in zip("ABCDEF", (18, 10, 24, 30, 70, 30)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO()
    wb.save(buf)
    name = quote(f"요구사항정의서_{draft.title}.xlsx")
    resp = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f"attachment; filename*=UTF-8''{name}"
    return resp
