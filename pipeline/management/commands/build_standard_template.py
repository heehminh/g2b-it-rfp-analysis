"""
옛 표준 양식(2022, pipeline/rfp_template/standard.json) 다시 만들기.
마법사의 '표준 양식'은 2026-12-10 부터 main.json (build_main_template) 이고, 이 파일은 기록용으로 둔다.

    python manage.py build_standard_template            # 원본이 없으면 내려받고, 만들어 저장
    python manage.py build_standard_template --check    # 저장하지 않고 지금 파일과 같은지만 확인
    python manage.py build_standard_template --src <폴더> # 원본 77쪽(p1.xhtml…p77.xhtml)이 있는 폴더
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from pipeline import rfpdoc
from pipeline.docs.layout import PREFIX
from pipeline.rfp_template.build import source, template, xhtml_layout

DEFAULT_SRC = Path("99_참고자료") / "표준양식_원본"


class Command(BaseCommand):
    help = "표준 양식(standard.json)을 원본 제안요청서 XHTML 에서 다시 만듦"

    def add_arguments(self, parser):
        parser.add_argument("--src", help=f"원본 XHTML 폴더 (기본 {DEFAULT_SRC})")
        parser.add_argument("--out", help="저장할 파일 (기본 pipeline/rfp_template/standard.json)")
        parser.add_argument("--check", action="store_true", help="저장하지 않고 지금 파일과 같은지만 확인")
        parser.add_argument("--no-download", action="store_true", help="원본이 없어도 내려받지 않음")

    def handle(self, *args, **o):
        src = Path(o["src"]) if o["src"] else Path(settings.BASE_DIR) / DEFAULT_SRC
        out = Path(o["out"]) if o["out"] else rfpdoc.STANDARD_2022_PATH

        bad = source.check(src)
        if bad and not o["no_download"]:
            self.stdout.write(f"원본 {len(bad)}쪽 내려받기 → {src}")
            source.download(src, bad, log=self.stdout.write)
            bad = source.check(src)
        if bad:
            raise CommandError(f"원본이 없거나 내용이 다름 ({len(bad)}쪽: {', '.join(bad[:5])}…). "
                               "원본 쪽이 바뀌었다면 template.py 의 줄 범위를 다시 맞춰야 합니다.")

        data, left = template.build(xhtml_layout.convert(source.read_pages(src)))
        text = template.dumps(data)
        body = "\n".join(c.get("body", "") for c in data["chapters"])
        n_tables = sum(1 for l in body.splitlines() if l.startswith(PREFIX))
        self.stdout.write(f"장 {len(data['chapters'])}개, 표 {n_tables}개")
        found = {w: n for w, n in left.items() if n}
        if found:
            raise CommandError(f"원본 기관·담당자 흔적이 남음: {found}")
        self.stdout.write("원본 기관·담당자 흔적 0건")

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
