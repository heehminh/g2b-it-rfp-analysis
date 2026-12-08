"""
HWP(5.x) / HWPX / PDF 문서에서 본문 텍스트 추출

- HWP: olefile 로 BodyText/Section* 스트림을 읽어 문단 텍스트(PARA_TEXT)만 추출
       표 셀은 '│' 로 구분해서 한 줄로 붙임 (요구사항 표 분석용)
- HWPX: zip 내부 Contents/section*.xml 을 토큰 단위로 읽어 HWP 와 같은 형식으로 추출
- PDF: 페이지별 텍스트 (=== [p.N] === 표시)
- 배포용(암호화) 문서는 추출 불가 -> 안내 문구 반환

명령: python manage.py extract_text <원본폴더 또는 파일> <출력폴더>
"""
import html
import re
import struct
import zipfile
import zlib
from pathlib import Path

import olefile

TAG_BEGIN = 0x10
TAG_PARA_HEADER = TAG_BEGIN + 50
TAG_PARA_TEXT = TAG_BEGIN + 51
TAG_CTRL_HEADER = TAG_BEGIN + 55
TAG_LIST_HEADER = TAG_BEGIN + 56

CHAR_CTRLS = {0, 10, 13, 24, 25, 26, 27, 28, 29, 30, 31}  # 1 wchar 크기


def para_text(buf: bytes) -> str:
    out, i, n = [], 0, len(buf) // 2
    while i < n:
        c = struct.unpack_from("<H", buf, i * 2)[0]
        if c >= 32:
            out.append(chr(c)); i += 1
        elif c in CHAR_CTRLS:
            if c in (10, 13):
                out.append("\n")
            elif c in (30, 31):
                out.append(" ")
            i += 1
        else:  # inline / extended control: 8 wchar
            if c == 9:
                out.append("\t")
            i += 8
    s = "".join(out)
    # 서로게이트 쌍(이모지·특수문자) 결합, 짝 없는 것은 대체문자로
    s = s.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    return s.rstrip("\n")


def records(data: bytes):
    pos, n = 0, len(data)
    while pos + 4 <= n:
        h = struct.unpack_from("<I", data, pos)[0]; pos += 4
        tag, level, size = h & 0x3FF, (h >> 10) & 0x3FF, (h >> 20) & 0xFFF
        if size == 0xFFF:
            size = struct.unpack_from("<I", data, pos)[0]; pos += 4
        yield tag, level, data[pos:pos + size]
        pos += size


def hwp_to_text(path: Path) -> str:
    ole = olefile.OleFileIO(str(path))
    header = ole.openstream("FileHeader").read()
    props = struct.unpack_from("<I", header, 36)[0]
    compressed, encrypted, distribution = props & 1, props & 2, props & 4
    if encrypted or distribution:
        return f"[추출 불가] 암호/배포용 문서입니다 (props={props:#x})"
    sections = sorted(
        (e for e in ole.listdir() if e[0] == "BodyText"),
        key=lambda e: int(re.sub(r"\D", "", e[1]) or 0))
    lines = []
    for entry in sections:
        raw = ole.openstream(entry).read()
        data = zlib.decompress(raw, -15) if compressed else raw
        # 표 셀(LIST_HEADER) 안 문단은 같은 행으로 이어 붙이기 위해 레벨 추적
        cell_level = None
        row = []
        for tag, level, payload in records(data):
            if tag == TAG_LIST_HEADER:
                cell_level = level
                row.append("│")
            elif tag == TAG_PARA_HEADER and cell_level is not None and level <= cell_level - 1:
                # 셀 밖으로 나온 문단 -> 표 행 종료
                if row:
                    lines.append(" ".join(row).strip()); row = []
                cell_level = None
            elif tag == TAG_PARA_TEXT:
                t = para_text(payload).replace("\n", " ").strip()
                if not t:
                    continue
                if cell_level is not None:
                    row.append(t)
                else:
                    lines.append(t)
        if row:
            lines.append(" ".join(row).strip())
    return "\n".join(lines)


HWPX_MAX_UNCOMPRESSED = 300 * 1024 * 1024

HWPX_TOKEN = re.compile(
    r"<hp:tbl\b[^>]*>|</hp:tbl>|<hp:tc\b[^>]*>|</hp:p>|<hp:t\b[^>]*/>|<hp:t\b[^>]*>(.*?)</hp:t>", re.S)


def hwpx_to_text(path: Path) -> str:
    """HWP 추출과 같은 형식: 표 밖 문단은 한 줄씩, 표(최상위)는 셀을 '│'로 이어 한 줄"""
    lines = []
    with zipfile.ZipFile(path) as z:
        # 압축 폭탄 방지: 풀었을 때 전체 크기 상한
        if sum(i.file_size for i in z.infolist()) > HWPX_MAX_UNCOMPRESSED:
            return "[추출 불가] 압축을 푼 크기가 너무 큽니다"
        names = sorted((n for n in z.namelist() if re.match(r"Contents/section\d+\.xml", n)),
                       key=lambda n: int(re.sub(r"\D", "", n) or 0))
        for n in names:
            xml = z.read(n).decode("utf-8", "replace")
            depth, para, row = 0, [], []
            for m in HWPX_TOKEN.finditer(xml):
                tok = m.group(0)
                if tok.startswith("<hp:tbl"):
                    if para and depth == 0:  # 표를 품은 문단의 앞부분 텍스트
                        lines.append(" ".join(para).strip()); para = []
                    depth += 1
                elif tok == "</hp:tbl>":
                    depth = max(depth - 1, 0)
                    if depth == 0 and row:
                        lines.append(" ".join(row).strip()); row = []
                elif tok.startswith("<hp:tc"):
                    if para:
                        row.append(" ".join(para)); para = []
                    row.append("│")
                elif tok == "</hp:p>":
                    t = " ".join(para).strip(); para = []
                    if not t:
                        continue
                    (row if depth > 0 else lines).append(t)
                elif m.group(1) is not None:
                    t = html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))
                    t = re.sub(r"\s+", " ", t).strip()
                    if t:
                        para.append(t)
            if row:
                lines.append(" ".join(row).strip())
    return "\n".join(l for l in lines if l.strip("│ "))


def pdf_to_text(path: Path) -> str:
    """PDF: 페이지별 텍스트 (표 구조는 유지되지 않음). pypdf 필요"""
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            return "[추출 불가] 암호화된 PDF입니다"
    pages = []
    for i, page in enumerate(reader.pages, 1):
        t = page.extract_text() or ""
        pages.append(f"\n=== [p.{i}] ===\n{t.strip()}")
    return "\n".join(pages).strip()


SUPPORTED = {".hwp", ".hwpx", ".pdf"}


def extract_file(path: Path) -> str | None:
    """지원 형식이면 텍스트, 아니면 None"""
    ext = path.suffix.lower()
    if ext in (".hwp", ".hwpx"):
        # 확장자가 실제 형식과 다른 파일이 있어(.hwpx인데 구형 HWP 등) 앞부분 내용으로 판별
        with open(path, "rb") as f:
            magic = f.read(4)
        if magic[:2] == b"PK":                       # zip -> HWPX
            return hwpx_to_text(path)
        if magic == bytes([0xD0, 0xCF, 0x11, 0xE0]):  # OLE -> 구형 HWP
            return hwp_to_text(path)
        return hwp_to_text(path) if ext == ".hwp" else hwpx_to_text(path)
    if ext == ".pdf":
        return pdf_to_text(path)
    return None
