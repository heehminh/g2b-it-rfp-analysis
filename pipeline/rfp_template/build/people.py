"""원본 담당자 이름·메일 아이디 찾기. 이름은 저장소에 글로 두지 않고 SHA-256 값만 둔다."""
import hashlib
import re


def sha(word: str) -> str:
    return hashlib.sha256(word.encode()).hexdigest()


def hits(body: str, shas: set) -> int:
    """한글 3자 조각(이름이 '홍길동차장'처럼 붙어 있어도)과 영숫자 낱말 중 SHA-256 이 shas 에 있는 개수"""
    words = re.findall(r"[A-Za-z0-9._]+", body)
    words += [run[i:i + 3] for run in re.findall(r"[가-힣]{3,}", body) for i in range(len(run) - 2)]
    return sum(sha(w) in shas for w in words)
