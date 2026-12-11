"""정리해 둔 표준 요구사항 글을 사전에 넣기 (상태: Claude 정리(확인 전))

    python manage.py apply_std_drafts 05_산출물/표준요구사항_정리/*.json
    python manage.py apply_std_drafts 파일.json --dry-run      # 바꿀 것만 보기

JSON: [{"field", "key", "name", "definition", "outputs": [...], "common": [...], "optional": [...]}, ...]
- common·optional 은 한 줄에 한 항목, 하위 항목은 '- ' 로 시작 (글머리 ￮ 는 넣지 않음, 초안 문체 기준이 붙임)
- 분야·묶음 키(field·key)로 찾으므로 사전을 다시 만들어도 다시 넣을 수 있음. 고치지 않은 줄은 기관 수 유지
- 사람이 이미 본 것(검토 완료·쓰지 않음)은 건너뜀
- 글에 다른 기관 이름·전화번호·전자우편이 있으면 넣지 않고 알림
"""
import json
import re

from django.core.management.base import BaseCommand, CommandError

from pipeline import drafting, stdreq
from pipeline.models import StdRequirement

_CONTACT = re.compile(r"\d{2,4}-\d{3,4}-\d{4}|[\w.+-]+@[\w-]+\.[\w.]+")


def problems(row: dict, orgs) -> list[str]:
    text = "\n".join([row.get("name", ""), row.get("definition", ""), *row.get("common", []), *row.get("optional", [])])
    out = [f"기관 이름 '{o}'" for o in orgs if len(o) >= 3 and o in text]
    if _CONTACT.search(text):
        out.append("전화번호·전자우편")
    if re.search(r"^[\s]*[￮○·ㅇ]", text, re.M):
        out.append("글머리(￮ 등)는 빼고 적어야 함")
    return out


class Command(BaseCommand):
    help = "정리해 둔 표준 요구사항 글(JSON)을 사전에 넣기"

    def add_arguments(self, parser):
        parser.add_argument("files", nargs="+")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **o):
        orgs = [n for n in drafting._org_names() if n]
        done = skipped = 0
        bad = []
        for path in o["files"]:
            with open(path, encoding="utf-8") as f:
                rows = json.load(f)
            for row in rows:
                e = StdRequirement.objects.filter(field=row["field"], key=row["key"]).first()
                if e is None:
                    self.stdout.write(f"  없음: {row['field']} {row['key']} ({row.get('name')})")
                    skipped += 1
                    continue
                if e.status in (StdRequirement.Status.REVIEWED, StdRequirement.Status.HIDDEN):
                    self.stdout.write(f"  사람이 이미 봄, 건너뜀: {e.name} ({e.get_status_display()})")
                    skipped += 1
                    continue
                why = problems(row, orgs)
                if why:
                    bad.append(f"{row['field']} {row.get('name')}: {', '.join(why)}")
                    continue
                items = stdreq.parse_items("\n".join(row["common"]), "\n".join(row.get("optional", [])), e.items)
                if not items:
                    raise CommandError(f"항목이 없음: {row.get('name')}")
                if not o["dry_run"]:
                    e.name = row["name"][:200]
                    e.definition = row.get("definition", "")[:500]
                    e.outputs = row.get("outputs", e.outputs)
                    e.items = items
                    e.status, e.reviewed_by, e.reviewed_at = StdRequirement.Status.DRAFTED, None, None
                    e.save()
                done += 1
        for b in bad:
            self.stderr.write("  넣지 않음 — " + b)
        self.stdout.write(f"{'(시험) ' if o['dry_run'] else ''}넣음 {done}개, 건너뜀 {skipped}개, 문제 {len(bad)}개")
