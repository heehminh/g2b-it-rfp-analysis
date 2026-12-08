"""
나라장터 입찰공고(용역)·사전규격(용역) 검색 → JSON·CSV 저장 (DB에 넣지 않는 탐색용)

    python manage.py g2b_search --name ERP                                 # 최근 7일 입찰공고 + 사전규격
    python manage.py g2b_search --dminstt 한국철도공사 --begin 20250101 --end 20261203
    python manage.py g2b_search --name 코레일 --begin 20250101 --api bid --tag KORAIL_name_코레일

결과: 01_데이터수집/raw/search/<태그>_bid.{json,csv}, <태그>_prespec.{json,csv}
"""
import csv
import json
from datetime import date, datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from pipeline.sources import g2b


def ymd(s: str) -> date:
    return datetime.strptime(s, "%Y%m%d").date()


def save(rows, cols, path: Path, kind: str):
    """JSON·CSV 저장. 담당자 이름·전화·이메일 등 개인정보는 남기지 않음 (g2b.sanitize: 저장할 키만 남김)"""
    rows = [g2b.sanitize(r, kind) for r in rows]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_suffix(".json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(path.with_suffix(".csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(cols.values())
        for r in rows:
            w.writerow([r.get(k, "") for k in cols])


class Command(BaseCommand):
    help = "나라장터 입찰공고·사전규격(용역) 기간 검색"

    def add_arguments(self, parser):
        parser.add_argument("--name", default="", help="공고명(사업명) 키워드")
        parser.add_argument("--ntce-instt", default="", help="공고기관명")
        parser.add_argument("--dminstt", default="", help="수요기관명")
        parser.add_argument("--begin", help="YYYYMMDD (기본: 종료일 6일 전)")
        parser.add_argument("--end", help="YYYYMMDD (기본: 오늘)")
        parser.add_argument("--api", choices=["bid", "prespec", "both"], default="both")
        parser.add_argument("--prespec-days", type=int, default=90, help="사전규격 1회 조회 일수")
        parser.add_argument("--info-only", action="store_true", help="입찰공고 중 정보화사업여부=Y 만 저장")
        parser.add_argument("--tag", help="결과 파일 이름 앞부분")

    def handle(self, *args, **o):
        end = ymd(o["end"]) if o["end"] else date.today()
        begin = ymd(o["begin"]) if o["begin"] else end - timedelta(days=6)
        if begin > end:
            raise CommandError("--begin 이 --end 보다 늦습니다.")
        filters = dict(name=o["name"], ntce_instt=o["ntce_instt"], dminstt=o["dminstt"])
        if not any(filters.values()) and (end - begin).days >= 7:
            raise CommandError("조건 없이 7일 넘게 조회하면 결과가 너무 많습니다. --name / --ntce-instt / --dminstt 를 지정하세요.")
        tag = o["tag"] or "_".join(v for v in filters.values() if v) or "all"
        tag += f"_{begin:%Y%m%d}_{end:%Y%m%d}"
        out = settings.RAW_DIR / "search"
        log = lambda s, e, n: self.stdout.write(f"  {s:%Y-%m-%d}~{e:%Y-%m-%d}: {n}건")

        try:
            if o["api"] in ("bid", "both"):
                rows = g2b.search_bids(begin, end, **filters, on_window=log)
                if o["info_only"]:
                    rows = [r for r in rows if r.get("infoBizYn") == "Y"]
                save(rows, g2b.BID_COLS, out / f"{tag}_bid", "bid")
                self.stdout.write(self.style.SUCCESS(f"[입찰공고] {len(rows)}건 → {out / (tag + '_bid.csv')}"))
            if o["api"] in ("prespec", "both"):
                rows = g2b.search_prespecs(begin, end, **filters, days=o["prespec_days"], on_window=log)
                save(rows, g2b.PRESPEC_COLS, out / f"{tag}_prespec", "prespec")
                self.stdout.write(self.style.SUCCESS(f"[사전규격] {len(rows)}건 → {out / (tag + '_prespec.csv')}"))
        except g2b.ApiError as e:
            raise CommandError(f"API 오류: {e}")
