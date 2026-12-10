"""
기본 양식(마법사의 '표준 양식', pipeline/rfp_template/main.json) 다시 만들기

    python manage.py build_main_template            # 만들어 저장
    python manage.py build_main_template --check    # 저장하지 않고 지금 파일과 같은지만 확인
    python manage.py build_main_template --src <파일> # 원본 HWPX (기본 99_참고자료/기본양식_원본/2제안요청서.hwpx.src)

원본: 'ERP시스템 통합운영 컨설팅 용역' 제안요청서(2026). 담당자 실명이 있어 저장소에 넣지 않는다.
보안 프로그램이 .hwpx 를 지우므로 확장자를 '.hwpx.src' 로 바꿔 둔다. 원본이 바뀌면(SHA-256 불일치) main_template.py 를 다시 맞춘다.
"""
import hashlib
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from pipeline import rfpdoc
from pipeline.docs import extract
from pipeline.docs.layout import PREFIX
from pipeline.rfp_template.build import main_template

DEFAULT_SRC = Path("99_참고자료") / "기본양식_원본" / "2제안요청서.hwpx.src"


def build_from(src: Path) -> tuple[str, dict]:
    """원본 HWPX → (main.json 글, 남은 원본 흔적). 원본이 기대한 파일이 아니면 CommandError"""
    if not src.exists():
        raise CommandError(f"원본이 없습니다: {src}")
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    if digest != main_template.SOURCE_SHA256:
        raise CommandError(f"원본 내용이 다릅니다 (SHA-256 {digest[:12]}…). main_template.py 를 다시 맞춰야 합니다.")
    data, left = main_template.build(extract.hwpx_layout(src))   # 확장자와 관계없이 HWPX(zip)로 읽음
    return main_template.dumps(data), left


class Command(BaseCommand):
    help = "기본 양식(main.json)을 원본 제안요청서 HWPX 에서 다시 만듦"

    def add_arguments(self, parser):
        parser.add_argument("--src", help=f"원본 HWPX (기본 {DEFAULT_SRC})")
        parser.add_argument("--check", action="store_true", help="저장하지 않고 지금 파일과 같은지만 확인")

    def handle(self, *args, **o):
        src = Path(o["src"]) if o["src"] else Path(settings.BASE_DIR) / DEFAULT_SRC
        out = rfpdoc.TEMPLATE_PATH
        text, left = build_from(src)
        n_tables = text.count(PREFIX)
        n_inner = text.count('\\"tb\\":')   # 장 본문(JSON 글) 안에서 따옴표가 \" 로 적힘
        n_runs = text.count('\\"rn\\":')
        self.stdout.write(f"표 {n_tables}개 (칸 안의 표가 있는 칸 {n_inner}개, 부분 모양이 있는 칸 {n_runs}개)")
        found = left
        if found:
            raise CommandError(f"원본 기관·담당자·사업 흔적이 남음: {found}")
        self.stdout.write("원본 기관·담당자·사업 흔적 0건")
        old = out.read_text(encoding="utf-8") if out.exists() else None
        if o["check"]:
            if old != text:
                raise CommandError(f"{out} 과 다름")
            self.stdout.write(self.style.SUCCESS(f"{out} 과 같음"))
            return
        if old == text:
            self.stdout.write(self.style.SUCCESS(f"바뀐 것 없음: {out}"))
            return
        out.write_text(text, encoding="utf-8")
        self.stdout.write(self.style.SUCCESS(f"저장: {out}"))
