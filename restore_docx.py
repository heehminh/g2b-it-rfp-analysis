"""지워진 Word 빈 서식 파일 되살리기. 이 PC에서는 보안 프로그램이 지우는 것으로 보임 (여러 번 지워짐)

    .venv/Scripts/python restore_docx.py

1. 저장소 백업 pipeline/rfp_template/default_docx.bak 이 없으면 git 에서 되살림
2. python-docx 의 templates/default.docx 가 없으면 백업을 복사
여러 번 실행해도 되며, 있는 파일은 건드리지 않음. 실패하면 종료 코드 1
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKUP = "pipeline/rfp_template/default_docx.bak"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        import docx
    except ImportError:
        print("python-docx 가 없습니다. .venv 의 python 으로 실행하세요.")
        return 1

    backup = ROOT / BACKUP
    if backup.exists():
        print(f"있음: {BACKUP}")
    else:
        subprocess.run(["git", "restore", "--", BACKUP], cwd=ROOT, check=True)
        print(f"되살림: {BACKUP}")

    target = Path(docx.__file__).parent / "templates" / "default.docx"
    if target.exists():
        print(f"있음: {target}")
    else:
        shutil.copyfile(backup, target)
        print(f"되살림: {target}")

    docx.Document()   # 열리는지 확인
    print("Word 빈 서식 정상")
    return 0


if __name__ == "__main__":
    sys.exit(main())
