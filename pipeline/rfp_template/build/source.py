"""표준 양식 원본: 공개된 공공기관 SW 용역 제안요청서(2022, HWP)를 웹 뷰어가 쪽마다 XHTML 로 바꾼 77쪽.

원본에는 담당자 이름·직통 번호가 있어 저장소에 넣지 않는다. 로컬 폴더(기본 99_참고자료/표준양식_원본/)에
내려받아 두고, 쪽마다 SHA-256(source_sha256.json)으로 같은 파일인지 확인한다.
"""
import hashlib
import json
import ssl
import urllib.request
from pathlib import Path

PAGES = 77
BASE_URL = "https://xn--3e0bx5e6xzftae3gxzpskhile.kr/result/2022-02/202202041642213279.hwp.files"
SHA_FILE = Path(__file__).with_name("source_sha256.json")


def page_name(i: int) -> str:
    return f"p{i}.xhtml"


def expected() -> dict[str, str]:
    return json.loads(SHA_FILE.read_text(encoding="utf-8"))


def check(src: Path) -> list[str]:
    """빠졌거나 내용이 다른 쪽 이름 목록 (빈 목록 = 모두 같음)"""
    bad = []
    for name, sha in expected().items():
        p = src / name
        if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != sha:
            bad.append(name)
    return bad


def download(src: Path, names: list[str], log=print) -> None:
    """빠졌거나 내용이 다른 쪽만 내려받음"""
    src.mkdir(parents=True, exist_ok=True)
    ctx = ssl.create_default_context()
    for name in names:
        i = int(name[1:].split(".")[0])
        req = urllib.request.Request(f"{BASE_URL}/{i}.xhtml", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, context=ctx, timeout=60) as r:
            (src / name).write_bytes(r.read())
        log(f"  내려받음 {name}")


def read_pages(src: Path) -> list[str]:
    return [(src / page_name(i)).read_text(encoding="utf-8", errors="replace") for i in range(1, PAGES + 1)]
