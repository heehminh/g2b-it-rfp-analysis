"""
이미 받아 둔 제안요청서 폴더(03_RFP수집)를 DB에 적재

    python manage.py import_rfps            # 03_RFP수집/RFP_수집목록.csv 기준
    python manage.py import_rfps --reparse  # 요구사항 다시 파싱

목록 CSV 열: 출처, 공고번호, 일자, 공고(발주)기관, 수요기관, 사업명, 금액, 계약방법, 제안요청서 파일, 폴더
각 폴더: meta.json(원본 응답), 원본/(첨부), 텍스트/(추출 텍스트)
여러 번 실행해도 중복 없이 같은 결과가 나옵니다.
"""
import csv
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from pipeline import keepcopy, store
from pipeline.models import Document, Notice, Project, Requirement, Run, Source
from pipeline.sources import g2b, korail

SOURCE_BY_LABEL = {
    "나라장터 입찰공고": Source.G2B_BID,
    "나라장터 사전규격": Source.G2B_PRESPEC,
    "코레일 전자조달 입찰공고": Source.KORAIL_BID,
    "코레일 전자조달 사전공개": Source.KORAIL_PRESPEC,
}


class Command(BaseCommand):
    help = "03_RFP수집 의 제안요청서 폴더를 DB에 적재"

    def add_arguments(self, parser):
        parser.add_argument("--index", default=str(settings.RFP_DIR / "RFP_수집목록.csv"))
        parser.add_argument("--reparse", action="store_true",
                            help="요구사항을 다시 파싱 (관리 화면에서 고쳤거나 태그를 검수한 문서는 건너뜀)")
        parser.add_argument("--discard-edits", action="store_true",
                            help="--reparse 때 고친 요구사항·검수한 태그가 있는 문서도 지우고 다시 파싱")

    def handle(self, *args, **o):
        index = Path(o["index"])
        if not keepcopy.guard(index):   # 사본(RFP_수집목록.csv.bak)과 맞춤, 지워졌으면 되살림
            raise CommandError(f"목록 파일이 없습니다: {index}")
        rows = list(csv.DictReader(open(index, encoding="utf-8-sig")))
        rows.sort(key=lambda r: str(store.to_date(r["일자"]) or ""))  # 이른 공고부터 → 원공고가 기준 문서
        run = Run.objects.create(kind="import", source="rfp_folders")
        counts = {"공고": 0, "신규 공고": 0, "첨부": 0, "같은 내용 문서": 0, "요구사항": 0, "고친 내용 보존": 0}
        try:
            for r in rows:
                self._one(r, o["reparse"], counts, o["discard_edits"])
        except Exception as e:
            run.status, run.message, run.finished, run.counts = Run.Status.FAIL, str(e), timezone.now(), counts
            run.save()
            raise
        run.status, run.finished, run.counts = Run.Status.OK, timezone.now(), counts
        run.save()
        self.stdout.write(self.style.SUCCESS(
            f"완료: " + ", ".join(f"{k} {v}" for k, v in counts.items())
            + f" | DB 전체: 사업 {Project.objects.count()}, 공고 {Notice.objects.count()}, "
              f"첨부 {Document.objects.count()}, 요구사항 {Requirement.objects.count()}"))

    def _one(self, r, reparse, counts, discard_edits=False):
        source = SOURCE_BY_LABEL.get(r["출처"])
        if not source:
            raise CommandError(f"알 수 없는 출처: {r['출처']}")
        folder = settings.RFP_DIR / r["폴더"].replace("\\", "/")
        if not folder.is_dir():
            raise CommandError(f"폴더가 없습니다: {r['폴더']} (목록 CSV의 폴더 열 확인)")
        meta_path = folder / "meta.json"
        raw = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}

        if source in (Source.G2B_BID, Source.G2B_PRESPEC) and raw:
            fields = store.g2b_fields(source, raw)
            raw = g2b.sanitize(raw, "bid" if source == Source.G2B_BID else "prespec")  # 개인정보 키 제외
        else:
            no = r["공고번호"].strip()
            fields = dict(notice_no=no, notice_ord=str(raw.get("stnum", "") or ""), title=r["사업명"],
                          org=r["공고(발주)기관"], demand_org=r["수요기관"], posted=store.to_date(r["일자"]),
                          amount=store.to_amount(r["금액"]), contract_method=r["계약방법"])
            raw = korail.sanitize(raw)
        notice, created = store.upsert_notice(source, fields, raw)
        project = store.assign_project(notice)
        docs = store.register_documents(notice, folder, rfp_name=r["제안요청서 파일"].strip())
        counts["공고"] += 1
        counts["신규 공고"] += created
        counts["첨부"] += len(docs)

        parsed = []
        for d in docs:
            if d.duplicate_of_id:
                counts["같은 내용 문서"] += 1
                continue
            if reparse and not discard_edits and d.parsed and store.has_manual_work(d):
                counts["고친 내용 보존"] += 1
                parsed.append(f"{d.file_name} 건너뜀(고친 요구사항·검수한 태그 있음, --discard-edits 로 덮어씀)")
                continue
            n = store.parse_document(d, force=reparse, discard_edits=discard_edits)
            if n is not None:
                counts["요구사항"] += n
                parsed.append(f"{d.file_name} {n}개")
        # 제안요청서가 모두 '같은 내용 문서'(재공고)이면 파싱 완료로 봄
        rfps = [d for d in docs if d.kind == Document.Kind.RFP]
        if rfps and all(d.parsed or (d.duplicate_of and d.duplicate_of.parsed) for d in rfps) \
                and notice.status in (Notice.Status.COLLECTED, Notice.Status.DOCS):
            notice.status = Notice.Status.PARSED
            notice.save(update_fields=["status"])

        self.stdout.write(f"[{notice.get_source_display()}] {notice.notice_no} → 사업#{project.pk} {project.name}"
                          + (f" | 파싱: {', '.join(parsed)}" if parsed else ""))
