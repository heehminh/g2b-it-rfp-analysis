"""
한국철도공사 전자조달 용역 입찰공고·사전공개 1건의 상세와 첨부 다운로드

    python manage.py korail_fetch --bid 9255692-00 --out "03_RFP수집/타기관/2026_한국철도공사_업무지원시스템통합구축"
    python manage.py korail_fetch --prespec 1000027149 --out "03_RFP수집/타기관/2026_한국철도공사_RAIL_AI_HUB구축_사전공개"
    python manage.py korail_fetch --bid 9255692-00 --list-only     # 첨부 목록만

<out>/meta.json (상세·의견), <out>/원본/NN_파일명 으로 저장합니다.
"""
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from pipeline.sources import korail


class Command(BaseCommand):
    help = "한국철도공사 전자조달 공고 1건 상세 + 첨부 다운로드"

    def add_arguments(self, parser):
        g = parser.add_mutually_exclusive_group(required=True)
        g.add_argument("--bid", help="용역 입찰공고번호 (예: 9255692-00)")
        g.add_argument("--prespec", help="사전공개 문서번호 (예: 1000027149)")
        parser.add_argument("--stnum", default="00", help="입찰공고 차수 (기본 00)")
        parser.add_argument("--out", help="저장 폴더 (프로젝트 폴더 기준 상대 경로 가능)")
        parser.add_argument("--list-only", action="store_true")

    def handle(self, *args, **o):
        if o["bid"]:
            d = korail.bid_detail(o["bid"], o["stnum"])
            meta = {"source": "ebid.korail.com", "kind": "입찰공고", "bidinv": o["bid"], "stnum": o["stnum"], "detail": d}
        else:
            d = korail.prespec_detail(o["prespec"])
            meta = {"source": "ebid.korail.com", "kind": "사전공개", "doknr": o["prespec"], "detail": d}
            try:
                meta["opinions"] = korail.prespec_opinions(o["prespec"])
            except Exception as e:  # 의견 조회 실패는 기록만
                meta["opinions_error"] = str(e)
        try:
            korail.check(d)
        except korail.EbidError as e:
            raise CommandError(str(e))

        docs = korail.doc_list(d)
        self.stdout.write(f"[{o['bid'] or o['prespec']}] 첨부 {len(docs)}개")
        for x in docs:
            self.stdout.write(f"  {x.get('flidx')}: {x.get('filnm')}")
        if o["list_only"] or not o["out"]:
            return

        out = Path(o["out"])
        out = out if out.is_absolute() else settings.BASE_DIR / out
        (out / "원본").mkdir(parents=True, exist_ok=True)
        # 담당자 이름·전화 등은 저장하지 않음
        (out / "meta.json").write_text(json.dumps(korail.sanitize(meta), ensure_ascii=False, indent=1), encoding="utf-8")
        korail.download_docs(d, out / "원본", prespec=bool(o["prespec"]), log=self.stdout.write)
