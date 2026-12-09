"""Word(.docx) → PDF. 같은 Word 파일을 PDF 로 바꿔 내려받게 함 (표·병합·글꼴이 Word 와 같게 나옴).

바꾸는 프로그램 (먼저 찾은 것):
1. LibreOffice (soffice) — 설치되어 있으면
2. Microsoft Word — PowerShell 로 Word COM 을 불러 '다른 이름으로 저장(PDF)'. pywin32 없이 됨
둘 다 없으면 PdfUnavailable.

Word 는 한 번에 여러 개를 열면 불안정해서 변환을 한 번에 하나씩만 함 (lock).
"""
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

TIMEOUT = 180   # 큰 제안요청서(표 200개 안팎)도 Word 로 20초 안쪽
_lock = threading.Lock()

_SOFFICE_PATHS = [r"C:\Program Files\LibreOffice\program\soffice.exe",
                  r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"]

# 경로는 명령 글에 넣지 않고 환경 변수로 넘김 (파일명에 따옴표·$ 등이 있어도 안전)
_WORD_PS = r"""
$ErrorActionPreference = 'Stop'
$w = New-Object -ComObject Word.Application
try {
  $w.Visible = $false
  $w.DisplayAlerts = 0
  $d = $w.Documents.Open($env:PDF_IN, $false, $true)
  try { $d.SaveAs2($env:PDF_OUT, 17) } finally { $d.Close($false) }
} finally {
  $w.Quit()
  [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($w)
}
"""


class PdfUnavailable(Exception):
    """PDF 로 바꿀 프로그램이 없거나 바꾸다 실패함 (메시지는 화면에 그대로 보여 줌)"""


def _soffice() -> str | None:
    found = shutil.which("soffice") or shutil.which("libreoffice")
    return found or next((p for p in _SOFFICE_PATHS if Path(p).exists()), None)


def _with_soffice(exe: str, src: Path, out_dir: Path) -> Path:
    subprocess.run([exe, "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(src)],
                   check=True, capture_output=True, timeout=TIMEOUT)
    return out_dir / (src.stem + ".pdf")


def _with_word(src: Path, out: Path) -> Path:
    if os.name != "nt" or not shutil.which("powershell"):
        raise PdfUnavailable("PDF로 바꿀 프로그램이 없습니다. Microsoft Word 또는 LibreOffice 를 설치하세요.")
    env = {**os.environ, "PDF_IN": str(src), "PDF_OUT": str(out)}
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-Command", _WORD_PS], env=env, capture_output=True, timeout=TIMEOUT)
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace") + r.stdout.decode("utf-8", "replace")
        if "80040154" in err or ("ComObject" in err and "Word.Application" in err):   # Word 미설치
            raise PdfUnavailable("PDF로 바꿀 프로그램이 없습니다. Microsoft Word 또는 LibreOffice 를 설치하세요.")
        raise PdfUnavailable("Word 로 PDF 를 만들지 못했습니다. 열려 있는 Word 창의 대화상자를 닫고 다시 시도하세요.")
    return out


def docx_to_pdf(data: bytes) -> bytes:
    """Word 파일 내용 → PDF 내용"""
    with _lock, tempfile.TemporaryDirectory(prefix="rfp_pdf_") as tmp:
        src = Path(tmp) / "doc.docx"
        src.write_bytes(data)
        out = Path(tmp) / "doc.pdf"
        try:
            exe = _soffice()
            pdf = _with_soffice(exe, src, Path(tmp)) if exe else _with_word(src, out)
        except subprocess.TimeoutExpired:
            raise PdfUnavailable("PDF 만들기가 너무 오래 걸려 멈췄습니다. 잠시 뒤 다시 시도하세요.")
        except subprocess.CalledProcessError:
            raise PdfUnavailable("LibreOffice 로 PDF 를 만들지 못했습니다.")
        if not pdf.exists() or pdf.stat().st_size == 0:
            raise PdfUnavailable("PDF 파일이 만들어지지 않았습니다.")
        return pdf.read_bytes()
