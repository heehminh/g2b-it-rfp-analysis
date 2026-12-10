"""사람이 관리하는 입력 파일(CSV 등)의 사본 — 보안 프로그램이 .csv·.docx 를 지우는 일이 있어서 (2026-12-10)

같은 폴더에 '<이름>.bak' 사본(예: IT용어사전.csv.bak)을 둔다. 확장자가 달라 지워지지 않음.
- 원본이 있으면: 사본이 없거나 내용이 다르면 사본을 새로 씀 (원본을 고치면 다음에 읽을 때 사본도 따라감)
- 원본이 없고 사본이 있으면: 사본으로 원본을 되살림

명령이 만드는 결과 CSV(동향 키워드, 검색 결과 등)는 다시 만들 수 있으니 쓰지 않는다.
"""
import shutil
from pathlib import Path

SUFFIX = ".bak"


def backup_path(path: Path) -> Path:
    return path.with_name(path.name + SUFFIX)


def guard(path) -> bool:
    """path 와 사본을 맞춤. 반환: path 가 (되살린 경우 포함) 있는지. 파일 쓰기에 실패해도 읽기는 막지 않음"""
    path = Path(path)
    bak = backup_path(path)
    try:
        if path.exists():
            if not bak.exists() or bak.read_bytes() != path.read_bytes():
                shutil.copyfile(path, bak)
        elif bak.exists():
            shutil.copyfile(bak, path)
    except OSError:
        pass
    return path.exists()
