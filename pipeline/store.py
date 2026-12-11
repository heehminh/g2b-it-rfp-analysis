"""
DB 저장 공통 로직 (수집기·적재 명령이 함께 사용)

- upsert_notice: (출처, 공고번호, 차수) 기준으로 넣거나 갱신 → 같은 구간을 다시 돌려도 중복 없음
- assign_project: 사전규격번호 연결 → 기관+정규화한 사업명 순으로 사업을 찾아 묶음
- register_documents: 첨부 폴더를 등록하고, 같은 사업 안에서 내용이 같은 문서(재공고 등)를 표시
- parse_document: 제안요청서 텍스트에서 요구사항을 뽑아 저장 (같은 내용 문서는 한 번만)
"""
import hashlib
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from django.conf import settings
from django.db import transaction

from . import gaps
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


# 공고를 받을 때마다 묶인 공고로 다시 계산하는 사업 칸. 관리 화면에서 고친 칸(Project.manual_fields)은 건너뜀
REFRESHED_FIELDS = ("first_seen", "name", "org", "demand_org", "amount")


def refresh_project(p: Project) -> None:
    """묶인 공고로 사업 정보 갱신: 최초 확인일 = 가장 이른 게시일, 이름·금액 = 가장 최근 공고.
    관리자가 직접 고친 칸은 그대로 둔다"""
    notices = list(p.notices.order_by("posted", "pk"))
    if not notices:
        return
    dated = [x.posted for x in notices if x.posted]
    latest = notices[-1]
    amounts = [x.amount for x in notices if x.amount]
    new = {
        "first_seen": min(dated) if dated else None,
        "name": TITLE_NOISE.sub("", latest.title).strip() or latest.title,
        "org": latest.org or p.org,
        "demand_org": latest.demand_org or p.demand_org,
        "amount": amounts[-1] if amounts else None,
    }
    keep = set(p.manual_fields or [])
    for field, value in new.items():
        if field not in keep:
            setattr(p, field, value)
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


def mark_duplicate(d: Document) -> list[Document]:
    """같은 사업 안에서 내용이 같은(SHA-256) 문서끼리 원본을 하나로 정함. 들어온 순서와 상관없이
    공고일 → 번호가 가장 이른 문서가 원본, 나머지는 그 사본. 단 사람이 요구사항을 고친 문서가 있으면 그것이 원본.
    원본이었다가 사본이 된 문서는 요구사항을 지움 (같은 요구사항이 두 번 세지지 않게).
    새로 원본이 된 문서는 호출한 쪽이 파싱함. 사본이 된 예전 원본 목록을 돌려줌"""
    n = d.notice
    if not n.project_id or not d.sha256:
        return []
    demoted = settle_duplicates(n.project_id, d.sha256)
    d.refresh_from_db(fields=["duplicate_of", "parsed"])   # 호출한 쪽이 바로 parse_document(d) 하므로 최신 상태로
    return demoted


def settle_duplicates(project_id, sha) -> list[Document]:
    group = list(Document.objects.filter(sha256=sha, notice__project_id=project_id).select_related("notice"))
    if len(group) < 2:
        return []
    original = min(group, key=lambda x: (not (x.parsed and has_manual_work(x)), x.notice.posted or date.max, x.pk))
    demoted = []
    for x in group:
        want = None if x.pk == original.pk else original.pk
        if x.duplicate_of_id == want:
            continue
        if x.duplicate_of_id is None:   # 원본이었다가 사본이 됨
            demoted.append(x)
        x.duplicate_of_id = want
        x.save(update_fields=["duplicate_of"])
    for x in demoted:
        if x.requirements.exists():
            x.requirements.all().delete()
            gaps.bump_version()
        x.parsed = False   # 나중에 다시 원본이 되면 파싱되도록
        x.save(update_fields=["parsed"])
    return demoted


def register_documents(n: Notice, folder: Path, rfp_name: str = "") -> list[Document]:
    """folder/원본/* 를 첨부로 등록 (folder/텍스트/<이름>.txt 가 있으면 함께).
    원본이 없고 텍스트만 남은 문서도 텍스트 기준으로 등록한다 (path 비움)"""
    originals = sorted(f for f in (folder / "원본").glob("*") if f.is_file())
    stems = {f.stem for f in originals}
    # 원본이 다시 생기면 텍스트만으로 등록했던 문서는 지움 (요구사항 중복 방지).
    # 단, 사람이 요구사항을 고쳤거나 태그를 검수한 문서는 지우지 않고 그 문서를 계속 쓴다 (원본은 등록하지 않음)
    kept = []
    for old in Document.objects.filter(notice=n, path="", file_name__in=stems):
        if has_manual_work(old):
            kept.append(old)
        else:
            old.delete()
            gaps.bump_version()
    if kept:
        keep_stems = {d.file_name for d in kept}
        originals = [f for f in originals if f.stem not in keep_stems]
    # 이미 원본으로 등록된 문서는 원본이 나중에 지워져도(보안 프로그램 등) 그 행을 그대로 쓴다
    registered = {Path(d.file_name).stem: d for d in Document.objects.filter(notice=n).exclude(path="")}
    text_only = sorted(t for t in (folder / "텍스트").glob("*.txt")
                       if t.stem not in stems and t.stem not in registered)
    docs = [d for s, d in registered.items() if s not in stems]
    for d in docs:  # 원본이 사라진 문서: 텍스트가 DB에 없고 파일이 남아 있으면 채움
        if not d.text and d.text_path and (settings.BASE_DIR / d.text_path).exists():
            d.text = (settings.BASE_DIR / d.text_path).read_text(encoding="utf-8")
            d.save(update_fields=["text"])
    for f in originals + text_only:
        is_text_only = f in text_only
        txt = f if is_text_only else folder / "텍스트" / (f.stem + ".txt")
        lay = folder / "텍스트" / (f.stem + LAYOUT_SUFFIX)
        name = f.stem if is_text_only else f.name
        kind = Document.Kind.RFP if rfp_name and f.name == rfp_name else doc_kind(f.name)
        d, _ = Document.objects.update_or_create(
            notice=n, file_name=name,
            defaults=dict(kind=kind, path="" if is_text_only else rel(f),
                          text_path=rel(txt) if txt.exists() else "",
                          text=txt.read_text(encoding="utf-8") if txt.exists() else "",
                          sha256=sha256(f), size=f.stat().st_size))
        if lay.exists() and not d.layout:
            d.layout = lay.read_text(encoding="utf-8")
            d.save(update_fields=["layout"])
        mark_duplicate(d)
        docs.append(d)
    docs += kept
    if docs and n.status == Notice.Status.COLLECTED:
        n.status = Notice.Status.DOCS
        n.save(update_fields=["status"])
    return docs


def doc_text(d: Document) -> str:
    """DB에 저장된 텍스트, 없으면 텍스트 파일"""
    if d.text:
        return d.text
    path = settings.BASE_DIR / d.text_path if d.text_path else None
    return path.read_text(encoding="utf-8") if path and path.exists() else ""


def has_manual_work(d: Document) -> bool:
    """사람이 손댄 요구사항이 있는 문서인가: 화면에서 고친 요구사항, 검수했거나 직접 붙인 기능 태그"""
    from django.db.models import Q
    from .models import Tag
    return d.requirements.filter(
        Q(edited=True) | Q(tags__reviewed=True) | Q(tags__method=Tag.Method.MANUAL)).exists()


def parse_document(d: Document, force: bool = False, discard_edits: bool = False) -> int | None:
    """제안요청서 요구사항 저장. 건너뛰면 None, 아니면 저장한 행 수.
    다시 파싱(force)은 기존 행을 지우고 새로 넣으므로, 사람이 손댄 문서(has_manual_work)는
    discard_edits=True 일 때만 다시 파싱한다"""
    if d.kind != Document.Kind.RFP or d.duplicate_of_id or not (d.text or d.text_path):
        return None
    if d.parsed and not force:
        return None
    if d.parsed and not discard_edits and has_manual_work(d):
        return None
    rows = reqparse.parse(doc_text(d))
    with transaction.atomic():
        # 다시 파싱하면 기존 행을 지우고 새로 넣음 (사람이 손댄 문서는 위에서 걸러짐)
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
    gaps.bump_version()   # SQLite는 지운 번호를 다시 쓸 수 있어 개수·최대 번호만으로는 바뀐 걸 모를 수 있음
    return len(rows)


def extract_now(f: Path, text_dir: Path) -> bool:
    """받은 파일 1개를 바로 텍스트로 (보안 프로그램이 원본을 지우기 전에). 텍스트를 만들었으면 True"""
    from .docs.extract import SUPPORTED, extract_file

    if f.suffix.lower() not in SUPPORTED:
        return False
    try:
        text = extract_file(f)
    except Exception:  # 손상·암호 문서
        text = None
    if not text:
        return False
    text_dir.mkdir(parents=True, exist_ok=True)
    (text_dir / (f.stem + ".txt")).write_text(text, encoding="utf-8")
    lay = layout_of(f)
    if lay:   # 표 모양 글은 확장자를 .txt 와 다르게 (텍스트만 남은 문서로 잘못 등록되지 않게)
        (text_dir / (f.stem + LAYOUT_SUFFIX)).write_text(lay, encoding="utf-8")
    return True


LAYOUT_SUFFIX = ".layout"


def layout_of(f: Path) -> str:
    """원본 파일 → 표 모양을 살린 글 (실패하면 빈 글)"""
    from .docs.extract import layout_file
    try:
        return layout_file(f) or ""
    except Exception:  # 손상 문서·예상 못 한 표 구조: 일반 텍스트만으로도 쓸 수 있으므로 무시
        return ""


# ---- 백그라운드 표 모양 글 (화면에서 올린 PDF). 무거운 PDF 는 30초 넘게 걸려 올리기 화면을 붙잡지 않게 함.
# 한 번에 하나씩(CPU 를 많이 씀). 끝나기 전에는 layout_text 가 빈 글을 돌려줌 → 화면은 '만드는 중' 안내, 표는 '칸 | 칸' 줄.
# 서버를 껐다 켜서 작업이 사라지면 layout 이 빈 채로 남고, 다음 layout_text 가 그 자리에서 만듦 (pdf_layout 시간 상한 안).
_LAYOUT_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="layout")
_PENDING: dict[int, tuple[float, threading.Event]] = {}   # 문서 pk → (등록 시각, 끝나면 set)
_PENDING_LOCK = threading.Lock()
PENDING_STALE = 900   # 이보다 오래된 '만드는 중' 표시는 버림 (작업이 멈춘 경우 대비)


def layout_later(d: Document, orig: Path) -> None:
    """d 의 표 모양 글을 원본 orig 에서 만들어 저장. PDF 이고 settings.LAYOUT_BACKGROUND 이면 백그라운드
    (지금 트랜잭션이 끝난 뒤 시작), 아니면 바로"""
    if not (getattr(settings, "LAYOUT_BACKGROUND", False) and orig.suffix.lower() == ".pdf"):
        lay = layout_of(orig)
        if lay:
            d.layout = lay
            d.save(update_fields=["layout"])
        return
    transaction.on_commit(lambda: _start_layout(d.pk, orig))


def _start_layout(pk: int, orig: Path) -> None:
    # '만드는 중' 표시도 커밋 뒤에: 트랜잭션이 되돌려지면 SQLite 가 그 pk 를 다른 문서에 다시 쓸 수 있음
    done = threading.Event()
    with _PENDING_LOCK:
        _PENDING[pk] = (time.monotonic(), done)
    _LAYOUT_POOL.submit(_build_layout, pk, orig, done)


def _build_layout(pk: int, orig: Path, done: threading.Event) -> None:
    from django.db import close_old_connections, connection
    try:
        lay = layout_of(orig)
        if lay:
            Document.objects.filter(pk=pk, layout="").update(layout=lay)
    finally:
        with _PENDING_LOCK:
            if _PENDING.get(pk, (0, None))[1] is done:
                del _PENDING[pk]
        done.set()
        close_old_connections()
        connection.close()


def layout_pending(d: Document) -> bool:
    """d 의 표 모양 글을 백그라운드로 만드는 중인가"""
    with _PENDING_LOCK:
        item = _PENDING.get(d.pk)
        if item and time.monotonic() - item[0] > PENDING_STALE:
            del _PENDING[d.pk]
            item = None
    return item is not None


def wait_layout(d: Document, timeout: float) -> bool:
    """백그라운드 표 모양 글을 timeout 초까지 기다림. 끝났거나 만드는 중이 아니면 True (d.layout 도 다시 읽음)"""
    with _PENDING_LOCK:
        item = _PENDING.get(d.pk)
    if item and not item[1].wait(timeout):
        return False
    d.refresh_from_db(fields=["layout"])
    return True


def layout_text(d: Document) -> str:
    """문서의 표 모양 글. 없고 원본이 남아 있으면 지금 만들어 저장(백그라운드로 만드는 중이면 빈 글). 그래도 없으면 빈 글"""
    if d.layout:
        return d.layout
    if layout_pending(d):
        return ""
    path = settings.BASE_DIR / d.path if d.path else None
    if path and path.exists():
        lay = layout_of(path)
        if lay:
            d.layout = lay
            d.save(update_fields=["layout"])
            return lay
    return ""


def layout_path(d: Document) -> Path | None:
    """문서의 '.layout' 파일 자리 (텍스트 파일 옆, extract_now 와 같은 이름). 텍스트 파일이 없으면 None"""
    return (settings.BASE_DIR / d.text_path).with_suffix(LAYOUT_SUFFIX) if d.text_path else None


def rebuild_layout(d: Document, force: bool = False, dry_run: bool = False) -> str:
    """문서 1건의 표 모양 글을 다시 만듦 → 결과 이름
    갱신: 원본에서 새로 만들어 저장(.layout 파일도) / 같음: 새로 만든 것이 저장된 것과 같음 /
    있음: 이미 있어 건너뜀(force 아님) / 파일에서: 원본은 없고 .layout 파일만 있어 DB 에 넣음 /
    실패: 원본은 있으나 만들지 못함 / 원본 없음 / 대상 아님(HWP·HWPX·PDF 아님)"""
    if Path(d.file_name).suffix.lower() not in (".hwp", ".hwpx", ".pdf"):
        return "대상 아님"
    if d.layout and not force:
        return "있음"
    orig = settings.BASE_DIR / d.path if d.path else None
    lay_file = layout_path(d)
    if not (orig and orig.exists()):
        if not d.layout and lay_file and lay_file.exists():
            if not dry_run:
                d.layout = lay_file.read_text(encoding="utf-8")
                d.save(update_fields=["layout"])
            return "파일에서"
        return "원본 없음"
    new = layout_of(orig)
    if not new:
        return "실패"
    if new == d.layout:
        return "같음"
    if not dry_run:
        d.layout = new
        d.save(update_fields=["layout"])
        if lay_file:
            lay_file.parent.mkdir(parents=True, exist_ok=True)
            lay_file.write_text(new, encoding="utf-8")
    return "갱신"


def ingest_folder(notice: Notice, folder: Path) -> tuple[list[Document], int]:
    """folder(원본/, 텍스트/)의 첨부를 공고에 등록하고 제안요청서 요구사항 저장. (문서 목록, 요구사항 수)
    파일명에 '제안요청서'가 없어도(과업지시서 등) 요구사항 표가 가장 많이 잡히는 문서를 제안요청서로 본다"""
    docs = register_documents(notice, folder)
    if not any(d.kind == Document.Kind.RFP and d.text for d in docs):
        scored = [(len(reqparse.parse(d.text)), d) for d in docs
                  if d.text and d.kind != Document.Kind.NOTICE and not d.duplicate_of_id]
        scored = [s for s in scored if s[0] > 0]
        if scored:
            best = max(scored, key=lambda s: s[0])[1]
            best.kind = Document.Kind.RFP
            best.save(update_fields=["kind"])
    nreq = sum(parse_document(d) or 0 for d in docs)
    if docs and notice.status == Notice.Status.COLLECTED:
        notice.status = Notice.Status.DOCS
        notice.save(update_fields=["status"])
    if notice.project_id:
        refresh_project(notice.project)
    return docs, nreq


# ---------------------------------------------------------------- 직접 등록 (화면 업로드)

NOTICE_NO_PATTERNS = [
    (re.compile(r"^(R\d{2}BK\d{8})(?:-(\d{3}))?$"), Source.G2B_BID, "000"),
    (re.compile(r"^(R\d{2}BD\d{8})$"), Source.G2B_PRESPEC, ""),
    (re.compile(r"^(\d{7}-\d{2})$"), Source.KORAIL_BID, "00"),
]


def identify_notice_no(text: str) -> tuple[str, str, str] | None:
    """공고번호 → (출처, 공고번호, 차수). 수집기가 쓰는 것과 같은 형태로 맞춰
    나중에 같은 공고를 수집해도 같은 행이 되게 한다. 형식을 모르면 None"""
    t = re.sub(r"\s+", "", text or "").upper()
    for pat, source, default_ord in NOTICE_NO_PATTERNS:
        m = pat.match(t)
        if m:
            no = m.group(1)
            ord_ = (m.group(2) if m.lastindex and m.lastindex >= 2 and m.group(2) else default_ord)
            return source, no, ord_
    return None


def find_document_by_hash(digest: str) -> Document | None:
    return Document.objects.filter(sha256=digest).select_related("notice__project").first()


def register_upload(*, title: str, org: str, demand_org: str = "", posted: date | None = None,
                    amount: int | None = None, notice_no: str = "", source: str = "",
                    detail_url: str = "", files: list[tuple[str, bytes]], rfp_names: set[str],
                    user=None, log=None) -> dict:
    """화면에서 올린 파일 등록 → 텍스트 추출 → 요구사항 파싱.

    - 이미 DB에 있는 파일(SHA-256 같음)은 건너뛰고 기존 사업을 알려 준다
    - 공고번호가 수집기 형식이면 같은 (출처, 번호, 차수)로 저장 → 나중에 수집해도 중복 없음
    - 이미 있는 공고에 붙일 때는 공고 정보(사업명 등)를 덮어쓰지 않는다
    반환: {"notice": Notice|None, "results": [{name, status, chars, reqs, kind, existing}]}
    """
    from .docs.extract import extract_file
    from .sources.http import safe_name

    results, new_files = [], []
    for name, data in files:
        digest = hashlib.sha256(data).hexdigest()
        existing = find_document_by_hash(digest)
        if existing:
            results.append(dict(name=name, status="이미 등록된 파일", existing=existing))
        else:
            new_files.append((name, data, digest))
    if not new_files:
        return {"notice": None, "results": results}

    ident = identify_notice_no(notice_no) if notice_no else None
    if source and ident and source != ident[0]:
        ident = (source, ident[1], ident[2])
    if ident:
        src, no, ord_ = ident
    elif notice_no:
        src, no, ord_ = source or Source.MANUAL, re.sub(r"\s+", "", notice_no), ""
    else:
        src, no, ord_ = Source.MANUAL, f"UP-{date.today():%Y%m%d}-{new_files[0][2][:8]}", ""

    notice, created = Notice.objects.get_or_create(
        source=src, notice_no=no, notice_ord=ord_,
        defaults=dict(title=title, org=org, demand_org=demand_org or org, posted=posted or date.today(),
                      amount=amount, detail_url=detail_url, uploaded_by=user,
                      raw={"직접등록": True, "원문링크": detail_url}))
    project = assign_project(notice)

    folder = settings.RFP_DIR / "직접등록" / safe_name(
        f"{notice.posted:%Y%m%d}_{normalize_org(notice.demand_org or notice.org)}_{notice.title}")[:120]
    (folder / "원본").mkdir(parents=True, exist_ok=True)
    (folder / "텍스트").mkdir(parents=True, exist_ok=True)
    # 번호는 DB 기준으로 매김: 원본이 지워졌거나 수집된 첨부와 이름이 같아도 겹치지 않게
    taken = set(notice.documents.values_list("file_name", flat=True))
    i = max((int(m.group(1)) for n in taken if (m := re.match(r"(\d+)_", n))), default=0)
    for name, data, digest in new_files:
        while True:
            i += 1
            fname = f"{i:02d}_{safe_name(name)}"
            orig = folder / "원본" / fname
            txt = folder / "텍스트" / (orig.stem + ".txt")
            if fname not in taken and not orig.exists() and not txt.exists():
                break
        taken.add(fname)
        orig.write_bytes(data)
        try:
            text = extract_file(orig)
        except Exception as e:  # 손상·암호 문서 등
            text, err = None, f"추출 실패: {e.__class__.__name__}"
        else:
            err = "" if text is not None else "지원하지 않는 형식"
        if text:
            txt.write_text(text, encoding="utf-8")
        kind = Document.Kind.RFP if name in rfp_names else doc_kind(name)
        d = Document.objects.create(
            notice=notice, file_name=fname, kind=kind, path=rel(orig),
            text_path=rel(txt) if text else "", text=text or "", sha256=digest, size=len(data))
        if text:
            layout_later(d, orig)
        mark_duplicate(d)
        reqs = parse_document(d)
        results.append(dict(name=name, status=err or "등록", chars=len(text or ""),
                            reqs=reqs, kind=d.get_kind_display(), document=d))
    if notice.status == Notice.Status.COLLECTED:
        notice.status = Notice.Status.DOCS
        notice.save(update_fields=["status"])
    refresh_project(project)
    return {"notice": notice, "created": created, "results": results}
