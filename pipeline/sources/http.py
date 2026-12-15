"""HTTP 공통: 재시도, 파일명 처리, 첨부 다운로드"""
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0"}
CTX = ssl.create_default_context()


def fetch(url: str, data: bytes | None = None, headers: dict | None = None,
          timeout: int = 60, retries: int = 3, wait: float = 2.0):
    """응답 (bytes, headers). 네트워크 오류는 retries 번까지 다시 시도"""
    req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})},
                                 method="POST" if data is not None else "GET")
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                return r.read(), r.headers
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == retries - 1:
                raise
            time.sleep(wait)


def filename_from_headers(headers, fallback: str) -> str:
    cd = headers.get("Content-Disposition", "") or ""
    m = re.search(r"filename\*=(?:UTF-8'')?([^;]+)", cd, re.I)
    if m:
        return urllib.parse.unquote(m.group(1).strip().strip('"'))
    m = re.search(r'filename="?([^";]+)"?', cd, re.I)
    if m:
        raw = m.group(1)
        for enc in ("utf-8", "cp949"):
            try:
                return urllib.parse.unquote(raw.encode("latin-1").decode(enc))
            except (UnicodeDecodeError, UnicodeEncodeError):
                continue
        return urllib.parse.unquote(raw)
    return fallback


def safe_name(name: str) -> str:
    # Windows 에서 못 쓰는 글자 + 탭 같은 제어 문자(공고 제목에 섞여 옴), 끝의 점·공백도 Windows 가 거부
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", name).strip()
    return name[:150].rstrip(" .") or "file"


def download_if(url: str, dest_dir: Path, index: int, accept, given_name: str = "",
                timeout: int = 120) -> tuple[Path | None, str]:
    """파일명을 응답 헤더에서 먼저 보고 accept(파일명)일 때만 본문을 받아 dest_dir/NN_파일명 으로 저장.
    반환: (저장 경로 또는 None, 파일명)"""
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
        name = safe_name(given_name or filename_from_headers(r.headers, f"file{index}"))
        if not accept(name):
            return None, name
        data = r.read()
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / f"{index:02d}_{name}"
    path.write_bytes(data)
    return path, name


def download(url: str, dest_dir: Path, index: int, given_name: str = "",
             headers: dict | None = None) -> Path:
    """첨부 1개를 dest_dir/NN_파일명 으로 저장"""
    data, h = fetch(url, headers=headers)
    name = safe_name(given_name or filename_from_headers(h, f"file{index}"))
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / f"{index:02d}_{name}"
    path.write_bytes(data)
    return path
