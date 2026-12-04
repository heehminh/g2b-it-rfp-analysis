"""
한국철도공사 전자조달 '사전공개 > 제안요청서' 목록에서 정보화 관련 건을 골라 저장

    python manage.py korail_rfps --list-only                  # 2025-01-01 ~ 오늘, 고른 목록만
    python manage.py korail_rfps                              # 고른 건 다운로드 → 텍스트 추출 → DB 등록
    python manage.py korail_rfps --begin 20261101             # 기간 지정 (주간 수집용)
    python manage.py korail_rfps --doknr 1000025911 1000026753

- 한 건씩 '다운로드 → 텍스트 추출 → DB 등록(텍스트 포함)'까지 끝내고 다음 건으로 넘어갑니다.
  (원본 파일이 나중에 지워져도 텍스트·요구사항은 DB에 남음)
- 이미 첨부가 등록된 문서번호는 건너뜁니다 (--force 로 다시 받기).
- 담당자 이름·전화 등 개인정보 필드는 저장하지 않습니다.
- 공식 OpenAPI가 아니므로 요청 사이 간격을 두고 소량만 사용합니다.
"""
import json
import re
import time
from datetime import date, datetime, timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from pipeline import store
from pipeline.docs import reqparse
from pipeline.docs.extract import SUPPORTED, extract_file
from pipeline.models import Document, Notice, Run, Source
from pipeline.sources import korail
from pipeline.sources.http import safe_name

WINDOW_DAYS = 90

# 사업명 기준 1차 선별 (정보시스템 구축·고도화·운영, ISP/ISMP, 정보보안·데이터 컨설팅)
INCLUDE = re.compile(
    r"시스템|정보화|정보보안|개인정보|ISP|ISMP|소프트웨어|SW|플랫폼|홈페이지|앱|(?<!안)전산|데이터|"
    r"(?<![A-Za-z])AI(?![A-Za-z])|인공지능|클라우드|ERP|포털|디지털트윈|RPA|챗봇|보안관제|모의해킹|"
    r"레일플러스|KOVIS|RAFIS|VOC|톡|사원증|승무일지", re.I)
# 요구사항 표가 없거나 정보시스템이 아닌 용역 (감리, 교육, 장비 점검, 연구·행사, 철도 설비 등)
EXCLUDE = re.compile(
    r"감리|교육|양성|아카데미|해커톤|홍보|박람회|점검보수|정밀점검|책임보수|X-?RAY|연구|행사|웹진|"
    r"ITX-마음|모의운전|중정비|고장수리|정보통신설비|간선\s*네트워크|지진감시|공기질|재무", re.I)

ORG = "한국철도공사"


def selected(row: dict) -> bool:
    t = row.get("prdnm", "")
    return bool(INCLUDE.search(t)) and not EXCLUDE.search(t)


def windows(begin: date, end: date):
    d = begin
    while d <= end:
        e = min(d + timedelta(days=WINDOW_DAYS - 1), end)
        yield d, e
        d = e + timedelta(days=1)


def ymd(s: str) -> date:
    return datetime.strptime(s, "%Y%m%d").date()


class Command(BaseCommand):
    help = "한국철도공사 사전공개 제안요청서 중 정보화 관련 건 저장 (다운로드 → 텍스트 → DB)"

    def add_arguments(self, parser):
        parser.add_argument("--begin", default="20250101", help="접수일자 시작 YYYYMMDD (기본 20250101)")
        parser.add_argument("--end", default="", help="접수일자 끝 YYYYMMDD (기본 오늘)")
        parser.add_argument("--doknr", nargs="*", help="이 문서번호만 (선별 규칙 무시)")
        parser.add_argument("--list-only", action="store_true", help="고른 목록만 출력")
        parser.add_argument("--force", action="store_true", help="이미 등록된 건도 다시 받기")
        parser.add_argument("--limit", type=int, default=0, help="최대 처리 건수 (0: 제한 없음)")

    def handle(self, *args, **o):
        begin = ymd(o["begin"])
        end = ymd(o["end"]) if o["end"] else date.today()
        rows = {}
        for b, e in windows(begin, end):
            for x in korail.rfp_list(b.strftime("%Y%m%d"), e.strftime("%Y%m%d")):
                rows[x["doknr"]] = x
            time.sleep(korail.DELAY)
        rows = sorted(rows.values(), key=lambda x: (x.get("regdt", ""), x["doknr"]))
        if o["doknr"]:
            want = set(o["doknr"])
            picked = [x for x in rows if x["doknr"] in want]
            missing = want - {x["doknr"] for x in picked}
            if missing:
                raise CommandError(f"기간 안에 없는 문서번호: {', '.join(sorted(missing))} (--begin 확인)")
        else:
            picked = [x for x in rows if selected(x)]
        self.stdout.write(f"목록 {len(rows)}건 중 {len(picked)}건 선택 ({begin} ~ {end})")

        done = set(Notice.objects.filter(source=Source.KORAIL_PRESPEC, documents__isnull=False)
                   .values_list("notice_no", flat=True))
        todo = [x for x in picked if o["force"] or x["doknr"] not in done]
        for x in picked:
            mark = "  " if x in todo else "✓ "
            self.stdout.write(f"{mark}{x.get('regdt')} {x['doknr']} {x.get('prdnm')}")
        if o["list_only"]:
            return
        if o["limit"]:
            todo = todo[:o["limit"]]

        run = Run.objects.create(kind="korail_rfps", source=Source.KORAIL_PRESPEC, window_begin=begin, window_end=end)
        counts = {"대상": len(todo), "완료": 0, "실패": 0, "첨부": 0, "요구사항": 0}
        lines = []
        for x in todo:
            try:
                msg, nd, nr = self._one(x)
                counts["완료"] += 1
                counts["첨부"] += nd
                counts["요구사항"] += nr
            except Exception as e:  # 한 건 실패해도 다음 건 계속
                counts["실패"] += 1
                msg = f"실패 {e.__class__.__name__}: {e}"
            line = f"{x['doknr']} {x.get('prdnm')} → {msg}"
            lines.append(line)
            self.stdout.write(line)
        run.finished = timezone.now()
        run.counts = counts
        run.status = Run.Status.OK if not counts["실패"] else (Run.Status.PARTIAL if counts["완료"] else Run.Status.FAIL)
        run.message = "\n".join(lines)
        run.save()
        self.stdout.write(self.style.SUCCESS("완료: " + ", ".join(f"{k} {v}" for k, v in counts.items())))

    def _one(self, x: dict) -> tuple[str, int, int]:
        doknr = x["doknr"]
        detail = korail.prespec_detail(doknr)
        korail.check(detail)
        time.sleep(korail.DELAY)
        folder = settings.RFP_DIR / "코레일_사전공개" / safe_name(f"{x.get('regdt', '')}_{doknr}_{x.get('prdnm', '')}")[:100]
        (folder / "원본").mkdir(parents=True, exist_ok=True)
        (folder / "텍스트").mkdir(parents=True, exist_ok=True)
        meta = {"source": "ebid.korail.com", "kind": "사전공개 제안요청서", "doknr": doknr,
                "list": korail.sanitize(x), "docs": korail.sanitize(korail.doc_list(detail))}
        (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")

        # 파일마다 받자마자 텍스트 추출 (보안 프로그램이 원본을 지우기 전에)
        def log(_msg):
            pass
        saved = korail.download_docs(detail, folder / "원본", prespec=True, log=log)
        for f in saved:
            if f.suffix.lower() in SUPPORTED:
                try:
                    text = extract_file(f)
                except Exception:  # 손상·암호 문서
                    text = None
                if text:
                    (folder / "텍스트" / (f.stem + ".txt")).write_text(text, encoding="utf-8")

        fields = dict(notice_no=doknr, notice_ord="", title=x.get("prdnm", "").strip(),
                      org=ORG, demand_org=ORG, posted=store.to_date(x.get("regdt")),
                      amount=store.to_amount(x.get("budget")) or None,
                      detail_url=f"{korail.BASE}/plan/rfpList.do")
        notice, _ = store.upsert_notice(Source.KORAIL_PRESPEC, fields, meta)
        project = store.assign_project(notice)
        docs = store.register_documents(notice, folder)

        # 요구사항 표가 있는 문서를 제안요청서로: 파일명에 '제안요청서'가 없어도(용역설계서 등) 표가 있으면
        has_rfp = any(d.kind == Document.Kind.RFP and d.text for d in docs)
        if not has_rfp:
            scored = [(len(reqparse.parse(d.text)), d) for d in docs
                      if d.text and d.kind != Document.Kind.NOTICE and not d.duplicate_of_id]
            scored = [s for s in scored if s[0] > 0]
            if scored:
                best = max(scored, key=lambda s: s[0])[1]
                best.kind = Document.Kind.RFP
                best.save(update_fields=["kind"])
        nreq = 0
        for d in docs:
            n = store.parse_document(d)
            nreq += n or 0
        if notice.status == Notice.Status.COLLECTED:
            notice.status = Notice.Status.DOCS
            notice.save(update_fields=["status"])
        store.refresh_project(project)
        texts = sum(1 for d in docs if d.text)
        result = f"첨부 {len(docs)}개(텍스트 {texts}) · " + (f"요구사항 {nreq}개" if nreq else "요구사항 표 없음")
        return result + f" · 사업#{project.pk}", len(docs), nreq
