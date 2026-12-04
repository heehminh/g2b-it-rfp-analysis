"""
DB 저장 공통 로직 (수집기·적재 명령이 함께 사용)

- upsert_notice: (출처, 공고번호, 차수) 기준으로 넣거나 갱신 → 같은 구간을 다시 돌려도 중복 없음
- assign_project: 사전규격번호 연결 → 기관+정규화한 사업명 순으로 사업을 찾아 묶음
- register_documents: 첨부 폴더를 등록하고, 같은 사업 안에서 내용이 같은 문서(재공고 등)를 표시
- parse_document: 제안요청서 텍스트에서 요구사항을 뽑아 저장 (같은 내용 문서는 한 번만)
"""
import hashlib
import re
from datetime import date
from pathlib import Path

from django.conf import settings
from django.db import transaction

from .docs import reqparse
from .models import Document, Notice, Project, Requirement, Source

# ---------------------------------------------------------------- 정규화

TITLE_NOISE = re.compile(
    r"[\(\[]\s*(?:재공고|재입찰|긴급|변경|정정|\d+\s*차\s*(?:공고)?)\s*[\)\]]|재공고|긴급")
TITLE_PUNCT = re.compile(r"[\s()\[\]{}<>·ㆍ,.:;_\-'\"“”‘’]")
ORG_NOISE = re.compile(r"\(주\)|㈜|주식회사|\(재\)|재단법인|\(사\)|사단법인|\s")


def normalize_title(title: str) -> str:
    return TITLE_PUNCT.sub("", TITLE_NOISE.sub("", title or "")).lower()


def normalize_org(org: str) -> str:
    return ORG_NOISE.sub("", org or "")


def project_key(org: str, title: str) -> str:
    return f"{normalize_org(org)}|{normalize_title(title)}"[:300]


def to_date(s) -> date | None:
    d = re.sub(r"\D", "", str(s or ""))[:8]
    try:
        return date(int(d[:4]), int(d[4:6]), int(d[6:8])) if len(d) == 8 else None
    except ValueError:
        return None


def to_amount(s) -> int | None:
    try:
        v = int(float(str(s).replace(",", "")))
    except (TypeError, ValueError):
        return None
    return v or None


def rel(path: Path) -> str:
    """프로젝트 폴더 기준 상대 경로 (DB에 절대 경로를 남기지 않음)"""
    try:
        return path.resolve().relative_to(settings.BASE_DIR.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


# ---------------------------------------------------------------- 나라장터 응답 → 필드

def g2b_fields(source: str, it: dict) -> dict:
    if source == Source.G2B_BID:
        return dict(
            notice_no=it.get("bidNtceNo", ""), notice_ord=it.get("bidNtceOrd", "") or "",
            prespec_no=it.get("bfSpecRgstNo", "") or "", title=it.get("bidNtceNm", ""),
            org=it.get("ntceInsttNm", ""), demand_org=it.get("dminsttNm", ""),
            posted=to_date(it.get("bidNtceDt")),
            amount=to_amount(it.get("presmptPrce")) or to_amount(it.get("asignBdgtAmt")),
            contract_method=it.get("cntrctCnclsMthdNm", "") or "",
            tech_ratio=str(it.get("techAbltEvlRt", "") or ""), price_ratio=str(it.get("bidPrceEvlRt", "") or ""),
            detail_url=it.get("bidNtceDtlUrl", "") or "")
    if source == Source.G2B_PRESPEC:
        return dict(
            notice_no=it.get("bfSpecRgstNo", ""), notice_ord="", prespec_no=it.get("bfSpecRgstNo", ""),
            title=it.get("prdctClsfcNoNm", ""), org=it.get("orderInsttNm", ""),
            demand_org=it.get("rlDminsttNm", ""), posted=to_date(it.get("rcptDt")),
            amount=to_amount(it.get("asignBdgtAmt")))
    raise ValueError(source)


# ---------------------------------------------------------------- 저장

def upsert_notice(source: str, fields: dict, raw: dict) -> tuple[Notice, bool]:
    fields = dict(fields)
    key = dict(source=source, notice_no=fields.pop("notice_no"), notice_ord=fields.pop("notice_ord", "") or "")
    return Notice.objects.update_or_create(**key, defaults={**fields, "raw": raw})


def _linked_project(n: Notice) -> Project | None:
    """사전규격 ↔ 입찰공고 번호로 이미 묶인 사업 찾기"""
    if n.prespec_no:
        other = (Notice.objects.filter(prespec_no=n.prespec_no, project__isnull=False)
                 .exclude(pk=n.pk).select_related("project").first())
        if other:
            return other.project
    bid_nos = [x.strip() for x in str(n.raw.get("bidNtceNoList", "") or "").split(",") if x.strip()]
    if bid_nos:
        nos = {b.split("-")[0] for b in bid_nos}
        other = Notice.objects.filter(notice_no__in=nos, project__isnull=False).select_related("project").first()
        if other:
            return other.project
    return None


# 같은 키라도 이 기간보다 떨어져 있으면 다른 사업 (매년 같은 이름으로 나오는 유지관리 갱신 등)
SAME_PROJECT_DAYS = 180


def _project_by_key(key: str, posted: date | None) -> Project | None:
    for p in Project.objects.filter(key=key).order_by("-first_seen"):
        dates = [d for d in p.notices.values_list("posted", flat=True) if d]
        if posted is None or not dates or min(abs((posted - d).days) for d in dates) <= SAME_PROJECT_DAYS:
            return p
    return None


def assign_project(n: Notice) -> Project:
    owner = n.demand_org or n.org
    project = n.project or _linked_project(n)
    if project is None:
        key = project_key(owner, n.title)
        project = _project_by_key(key, n.posted) or Project.objects.create(
            key=key, name=n.title, org=n.org, demand_org=n.demand_org)
    n.project = project
    n.save(update_fields=["project"])
    refresh_project(project)
    return project


def refresh_project(p: Project) -> None:
    """묶인 공고로 사업 정보 갱신: 최초 확인일 = 가장 이른 게시일, 이름·금액 = 가장 최근 공고"""
    notices = list(p.notices.order_by("posted", "pk"))
    if not notices:
        return
    dated = [x.posted for x in notices if x.posted]
    p.first_seen = min(dated) if dated else None
    latest = notices[-1]
    p.name = TITLE_NOISE.sub("", latest.title).strip() or latest.title
    p.org = latest.org or p.org
    p.demand_org = latest.demand_org or p.demand_org
    amounts = [x.amount for x in notices if x.amount]
    p.amount = amounts[-1] if amounts else None
    p.save()


DOC_KIND = [
    (re.compile(r"제안요청서"), Document.Kind.RFP),
    (re.compile(r"과업지시서|과업내용서|용역설계서"), Document.Kind.SPEC),
    (re.compile(r"공고문|공고서|입찰공고|재공고문"), Document.Kind.NOTICE),
]


def doc_kind(file_name: str) -> str:
    return next((k for p, k in DOC_KIND if p.search(file_name)), Document.Kind.OTHER)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def register_documents(n: Notice, folder: Path, rfp_name: str = "") -> list[Document]:
    """folder/원본/* 를 첨부로 등록 (folder/텍스트/<이름>.txt 가 있으면 함께).
    원본이 없고 텍스트만 남은 문서도 텍스트 기준으로 등록한다 (path 비움)"""
    originals = sorted(f for f in (folder / "원본").glob("*") if f.is_file())
    stems = {f.stem for f in originals}
    # 원본이 다시 생기면 텍스트만으로 등록했던 문서는 지움 (요구사항 중복 방지)
    Document.objects.filter(notice=n, path="", file_name__in=stems).delete()
    # 이미 원본으로 등록된 문서는 원본이 나중에 지워져도(보안 프로그램 등) 그 행을 그대로 쓴다
    registered = {Path(d.file_name).stem: d for d in Document.objects.filter(notice=n).exclude(path="")}
    text_only = sorted(t for t in (folder / "텍스트").glob("*.txt")
                       if t.stem not in stems and t.stem not in registered)
    docs = [d for s, d in registered.items() if s not in stems]
    for f in originals + text_only:
        is_text_only = f in text_only
        txt = f if is_text_only else folder / "텍스트" / (f.stem + ".txt")
        name = f.stem if is_text_only else f.name
        kind = Document.Kind.RFP if rfp_name and f.name == rfp_name else doc_kind(f.name)
        d, _ = Document.objects.update_or_create(
            notice=n, file_name=name,
            defaults=dict(kind=kind, path="" if is_text_only else rel(f),
                          text_path=rel(txt) if txt.exists() else "",
                          sha256=sha256(f), size=f.stat().st_size))
        if n.project_id and d.duplicate_of_id is None:
            same = (Document.objects.filter(sha256=d.sha256, notice__project_id=n.project_id,
                                            duplicate_of__isnull=True)
                    .exclude(pk=d.pk).order_by("notice__posted", "pk").first())
            if same and (same.notice.posted or date.max) <= (n.posted or date.max):
                d.duplicate_of = same
                d.save(update_fields=["duplicate_of"])
        docs.append(d)
    if docs and n.status == Notice.Status.COLLECTED:
        n.status = Notice.Status.DOCS
        n.save(update_fields=["status"])
    return docs


def parse_document(d: Document, force: bool = False) -> int | None:
    """제안요청서 요구사항 저장. 건너뛰면 None, 아니면 저장한 행 수"""
    if d.kind != Document.Kind.RFP or d.duplicate_of_id or not d.text_path:
        return None
    if d.parsed and not force:
        return None
    rows = reqparse.parse((settings.BASE_DIR / d.text_path).read_text(encoding="utf-8"))
    with transaction.atomic():
        # 다시 파싱하면 기존 행을 지우고 새로 넣음 (기능 태그 검수가 시작되면 보존 방식으로 바꿀 것)
        d.requirements.all().delete()
        Requirement.objects.bulk_create([
            Requirement(document=d, project_id=d.notice.project_id, seq=i, req_id=r["요구사항ID"],
                        category=r["분류"], name=r["명칭"][:500], definition=r["정의"],
                        detail=r["세부내용"], detail_count=r["세부항목수"], output=r["산출정보"])
            for i, r in enumerate(rows, 1)])
        d.parsed = True
        d.save(update_fields=["parsed"])
        n = d.notice
        if n.status in (Notice.Status.COLLECTED, Notice.Status.DOCS):
            n.status = Notice.Status.PARSED
            n.save(update_fields=["status"])
    return len(rows)
