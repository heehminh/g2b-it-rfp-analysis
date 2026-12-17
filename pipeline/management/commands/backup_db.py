"""DB 백업 (db.sqlite3 → db.sqlite3.bak-YYYYMMDD-<이름>)

    python manage.py backup_db before-group3        # DB 구조를 바꾸기 전에
    python manage.py backup_db before-group3 --to D:/백업/rfp.sqlite3

WAL 모드(2026-12-17 부터)에서는 최근 저장 내용이 db.sqlite3-wal 에 따로 있어 db.sqlite3 파일만 복사하면 빠질 수 있다.
SQLite 백업 API 로 그 시점의 DB 전체를 한 파일로 만든다 (다른 수집이 쓰는 중에도 됨).

되살리기: 수집·웹 서버 등 DB 를 쓰는 프로그램을 모두 끄고, db.sqlite3-wal·db.sqlite3-shm 을 지운 뒤 백업 파일을 db.sqlite3 로 복사.
(-wal 파일이 남은 채로 옛 백업을 덮으면 DB 가 깨질 수 있음)
"""
import sqlite3
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


def backup(src: Path, dst: Path) -> Path:
    if dst.exists():
        raise FileExistsError(dst)
    a = sqlite3.connect(src, timeout=120)
    b = sqlite3.connect(dst)
    try:
        with b:
            a.backup(b)
    finally:
        b.close()
        a.close()
    return dst


class Command(BaseCommand):
    help = "DB 를 한 파일로 백업 (WAL 모드에서도 빠지는 내용 없이)"

    def add_arguments(self, parser):
        parser.add_argument("name", help="백업 이름 (파일 이름 db.sqlite3.bak-YYYYMMDD-<이름>)")
        parser.add_argument("--to", help="저장할 파일 경로 (기본: DB 옆)")

    def handle(self, *a, **o):
        src = Path(settings.DATABASES["default"]["NAME"])
        if not src.exists():
            raise CommandError(f"DB 파일이 없습니다: {src}")
        dst = Path(o["to"]) if o["to"] else src.with_name(f"{src.name}.bak-{date.today():%Y%m%d}-{o['name']}")
        try:
            backup(src, dst)
        except FileExistsError:
            raise CommandError(f"이미 있는 파일입니다: {dst}")
        self.stdout.write(self.style.SUCCESS(f"백업했습니다: {dst} ({dst.stat().st_size / 1e6:,.0f}MB)"))
