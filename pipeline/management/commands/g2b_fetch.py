"""
나라장터 공고 1건의 첨부(제안요청서 등) 다운로드

    # 사전규격: 기간+키워드로 검색해서 사전규격번호로 1건 선택
    python manage.py g2b_fetch --prespec R26BD00309774 --name ERP --begin 20261127 --end 20261203 \
        --out "03_RFP수집/타기관/2026_포항테크노파크_ERP그룹웨어구축"

    # 입찰공고: g2b_search 가 저장한 JSON 에서 공고번호로 1건 선택
    python manage.py g2b_fetch --bid R26BK01352298 --json 01_데이터수집/raw/search/xxx_bid.json \
        --out "03_RFP수집/타기관/2026_코레일테크_정보시스템통합유지관리"

<out>/meta.json (원본 응답), <out>/원본/NN_파일명 으로 저장합니다.
"""
import json
import urllib.error
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from pipeline.sources import g2b
from pipeline.sources.http import download


class Command(BaseCommand):
    help = "나라장터 사전규격·입찰공고 1건의 첨부 다운로드"

    def add_arguments(self, parser):
        g = parser.add_mutually_exclusive_group(required=True)
        g.add_argument("--prespec", help="사전규격등록번호")
        g.add_argument("--bid", help="입찰공고번호")
        parser.add_argument("--ord", help="입찰공고 차수 (없으면 가장 큰 차수)")
        parser.add_argument("--name", default="", help="사전규격 검색 키워드")
        parser.add_argument("--begin", help="사전규격 검색 시작 YYYYMMDD")
        parser.add_argument("--end", help="사전규격 검색 끝 YYYYMMDD")
        parser.add_argument("--json", help="입찰공고 검색 결과 JSON")
        parser.add_argument("--out", required=True, help="저장 폴더 (프로젝트 폴더 기준 상대 경로 가능)")

    def handle(self, *args, **o):
        out = Path(o["out"])
        out = out if out.is_absolute() else settings.BASE_DIR / out

        if o["prespec"]:
            if not (o["begin"] and o["end"]):
                raise CommandError("사전규격은 --begin, --end 가 필요합니다.")
            d = lambda s: datetime.strptime(s, "%Y%m%d").date()
            items = g2b.search_prespecs(d(o["begin"]), d(o["end"]), name=o["name"])
            hits = [it for it in items if it.get("bfSpecRgstNo") == o["prespec"]]
            if not hits:
                raise CommandError(f"{o['prespec']} 를 찾지 못했습니다. (검색결과 {len(items)}건)")
            it, links = hits[0], g2b.prespec_doc_links(hits[0])
            self.stdout.write(f"[{it['bfSpecRgstNo']}] {it.get('prdctClsfcNoNm')}")
            self.stdout.write(f"  발주 {it.get('orderInsttNm')} / 실수요 {it.get('rlDminsttNm')} / 배정예산 {it.get('asignBdgtAmt')}")
        else:
            if not o["json"]:
                raise CommandError("입찰공고는 --json (g2b_search 결과) 이 필요합니다.")
            rows = json.loads(Path(o["json"]).read_text(encoding="utf-8"))
            hits = [r for r in rows if r.get("bidNtceNo") == o["bid"] and (not o["ord"] or r.get("bidNtceOrd") == o["ord"])]
            if not hits:
                raise CommandError(f"{o['bid']} 를 {o['json']} 에서 찾지 못했습니다.")
            it = max(hits, key=lambda r: r.get("bidNtceOrd", ""))
            links = g2b.bid_doc_links(it)
            self.stdout.write(f"[{it['bidNtceNo']}-{it.get('bidNtceOrd')}] {it.get('bidNtceNm')}")
            self.stdout.write(f"  {it.get('ntceInsttNm')} / 수요 {it.get('dminsttNm')} / 추정가격 {it.get('presmptPrce')}")

        (out / "원본").mkdir(parents=True, exist_ok=True)
        meta = g2b.sanitize(it, "prespec" if o["prespec"] else "bid")  # 담당자 정보 등은 남기지 않음
        (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        for i, url, name in links:
            try:
                path = download(url, out / "원본", i, name)
            except urllib.error.URLError as e:
                self.stdout.write(self.style.WARNING(f"  파일{i} 실패: {e}"))
                continue
            self.stdout.write(f"  파일{i}: {path.name} ({path.stat().st_size:,} bytes)")
