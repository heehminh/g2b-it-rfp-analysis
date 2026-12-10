"""
HWP / HWPX / PDF 본문 텍스트 추출

    python manage.py extract_text "<원본폴더 또는 파일>" "<출력폴더>"
"""
from pathlib import Path

from django.core.management.base import BaseCommand

from pipeline.docs.extract import extract_file
from pipeline.store import LAYOUT_SUFFIX, layout_of


class Command(BaseCommand):
    help = "HWP/HWPX/PDF 본문 텍스트 추출 (표 셀은 │ 로 구분)"

    def add_arguments(self, parser):
        parser.add_argument("src", help="원본 폴더 또는 파일")
        parser.add_argument("dst", help="출력 폴더")

    def handle(self, *args, **o):
        src, dst = Path(o["src"]), Path(o["dst"])
        dst.mkdir(parents=True, exist_ok=True)
        files = [src] if src.is_file() else sorted(p for p in src.iterdir() if p.is_file())
        for f in files:
            text = extract_file(f)
            if text is None:
                self.stdout.write(f"건너뜀(미지원 형식): {f.name}")
                continue
            out = dst / (f.stem + ".txt")
            out.write_text(text, encoding="utf-8")
            # 표 모양 글도 지금 남김 (보안 프로그램이 원본을 지우면 나중에 만들 수 없음. import_rfps 가 DB 에 넣음)
            lay = layout_of(f)
            if lay:
                (dst / (f.stem + LAYOUT_SUFFIX)).write_text(lay, encoding="utf-8")
            self.stdout.write(f"{f.name} -> {out.name}  ({len(text):,}자, {text.count(chr(10)) + 1:,}줄)")
