"""기본 양식(main.json) 만들기: 공공기관 정보화 컨설팅 용역 제안요청서(HWPX, 2026) → 마법사 '표준 양식'.

원본은 담당자 실명·직통 번호가 있어 저장소에 넣지 않고 로컬 99_참고자료/기본양식_원본/ 에 둔다
(보안 프로그램이 .hwpx 를 지우므로 확장자를 '.hwpx.src' 로 바꿔 둠).

- Ⅰ 사업 개요·Ⅴ 상세 요구사항: 초안이 새로 씀 (overview·requirements)
- Ⅱ 주요 현황·Ⅲ 제안요청 내용·Ⅳ 추진체계 및 일정: 옛 사업 내용 → 소제목만 남기고 '[작성 필요: …]' 안내.
  Ⅲ 의 사업명·기간·사업비·계약방법은 자리표시({사업명} 등)로 초안 값을 채움
- Ⅵ~Ⅹ: 원문 그대로. 기관명·담당자는 자리표시, 사업마다 다른 조항('본 사업은 …')은 '[확인 필요]'
"""
import json
import re

from pipeline import rfpdoc
from pipeline.docs import layout
from pipeline.docs.layout import PREFIX
from pipeline.rfp_template.build import people

SOURCE_SHA256 = "e815e160c1fa1c35ad2e524881fab34e26a0a2c9932ca6ed9da6293db872766b"

# 원본 기관·사업 흔적과 전화번호·이메일 형식. 하나라도 남으면 실패로 알림 (정규식)
LEFTOVERS = (r"\d{2,4}[)\-.]\s?\d{3,4}[-.]\d{4}", r"[\w.+-]+@[\w-]+\.[\w.]+", "대전광역시", "중앙로 240", "철도공사",
             "KORAIL", r"\bSR\b", "고속철도", "98,000,000", "ERP", "SAP", "KOVIS", "통합운영", "AI혁신처", "AI전략본부")
# 원본 담당자 이름·메일 아이디는 저장소에 글로 두지 않고 SHA-256 만 둔다
PERSON_SHA256 = {
    "753c361b21e53a088ae69a2601993479c97deea903a26f59e6f20acf82427354",
    "8a04166411f682bcfb523a2870e6b4b2b280df7a2db630a292e0df9e663a2b5f",
    "91baac94bffbe39b7cdc57b9002ffd369451a242d555341732c0fae257d1d914",
    "6eb816024fb6d59c2c2caeabbe889f5e5b9db5789abde3e0da5185d3da10c564",
}


def leftovers(body: str) -> dict:
    """→ {흔적: 개수} (남은 것만). 이름은 한글 3자 조각·영숫자 낱말마다 SHA-256 을 맞춰 봄"""
    found = {w: n for w in LEFTOVERS if (n := len(re.findall(w, body)))}
    if n := people.hits(body, PERSON_SHA256):
        found["담당자 이름"] = n
    return found

CHECK = "[확인 필요] "
PLACEHOLDERS = ["{발주기관}", "{사업명}", "{사업기간}", "{사업예산}", "{계약방식}", "{담당부서}", "{담당자}", "{연락처}"]

STATUS = [
    "가. 현황 및 문제점",
    "□ 현 황",
    "[작성 필요: 대상 시스템·업무의 현재 모습(사용 중인 시스템·솔루션과 버전, 주요 기능·모듈, 이용 현황 등). 표로 정리해도 됩니다]",
    "□ 문제점",
    "[작성 필요: 현재 시스템·업무의 문제점을 '◦ (문제 요약) 설명' 형식으로 적습니다]",
    "나. 개선방향",
    "[작성 필요: 문제점별 개선 방향을 '◦ (개선 과제) 설명' 형식으로 적습니다]",
]
REQUEST = [
    "가. 사업개요",
    "◦ (사 업 명) {사업명}",
    "◦ (사업기간) {사업기간}",
    "◦ (사 업 비) {사업예산}",
    "◦ (계약방법) {계약방식}",
    "나. 제안요청 내용",
    "[작성 필요: 사업자가 할 과업을 분야별로 '◦ (분야)' 아래 '- 세부 과업' 형식으로 적습니다. "
    "요구사항별 상세 내용은 '상세 요구사항' 장에 있습니다]",
]
CONTACT = ["나) 담당부서 : {발주기관} {담당부서}", "담당자 : {담당자}", "Tel : {연락처}"]


def norm(s: str) -> str:
    """원문 한 줄(또는 표 칸 글) → 기관명은 자리표시로, 사업마다 다른 실적 기준은 작성 필요로"""
    s = s.replace("한국철도공사", "{발주기관}").replace("우리공사", "{발주기관}").replace("철도공사", "{발주기관}")
    s = re.sub(r"(동등이상 실적|유사분야 실적)\s*:\s*.*", r"\1 : [작성 필요: 인정할 실적]", s)
    s = s.replace("본 사업의 컨설팅을 통해 산출된", "본 사업으로 산출된")
    return s


def _lines(body: str) -> list[str]:
    return [layout.map_text(x, norm) for x in body.split("\n") if x.strip()]


def _check_lines(lines: list[str]) -> list[str]:
    """'본 사업은 …'(사업마다 다른 조항)과 사업 규모·업종에 따라 달라지는 참가 자격에 '[확인 필요]'"""
    out, noted = [], False
    for x in lines:
        plain = not x.startswith(PREFIX)
        if plain and ("본 사업은" in x or "소기업·소상공인 확인서" in x or re.match(r"① .*② .*③", x)):
            x = CHECK + x
        out.append(x)
        flat = layout.flat(x)
        if not plain and not noted and "평가항목" in flat and "배점" in flat and "비계량" in flat:
            out.append(CHECK + "평가항목과 배점은 사업 특성에 맞게 조정하세요.")   # 첫 평가 표 뒤에 한 번
            noted = True
    return out


def _proposal(lines: list[str]) -> list[str]:
    """Ⅵ 제안서 작성: 문의 담당자(주소·실명·전화·메일) → 자리표시"""
    out, skip = [], False
    for x in lines:
        if x.startswith("나) 담당부서"):
            out += CONTACT
            skip = True
            continue
        if skip and (x.startswith("마.") or re.match(r"^[가-하]\. ", x)):
            skip = False
        if not skip:
            out.append(x)
    return out


def _schedule(lines: list[str]) -> list[str]:
    """Ⅳ 추진체계 및 일정: 조직도(옛 사업 부서)는 빼고 안내, 일정표(계약~결과확정)는 예시로 남김"""
    i = next(i for i, x in enumerate(lines) if x.startswith(PREFIX) and "착수보고" in layout.flat(x))
    caption = [lines[i - 1]] if i and re.fullmatch(r"<.*>", lines[i - 1]) else []   # 표 캡션 '< 추 진 일 정 >'
    note = next(x for x in lines if x.startswith("※ 상기 일정은 예시"))
    return ["가. 추진체계",
            "[작성 필요: 발주기관(사업총괄·사업관리 부서)과 사업자(사업관리자·수행팀)의 추진 조직과 역할]",
            "나. 추진일정", "◦ 사업 진행 : {사업기간}", *caption, lines[i], note]


def build(text: str) -> tuple[dict, dict[str, int]]:
    """원본 HWPX 의 표 모양 글 → (main.json 내용, 남은 원본 흔적 {패턴: 개수} — 모두 0 이어야 함)"""
    secs = {s["title"]: s["body"] for s in rfpdoc.outline(text)}
    want = ["사업 개요", "주요 현황", "제안요청 내용", "추진체계 및 일정", "상세 요구사항", "제안서 작성",
            "안내사항 및 제안서 평가", "보안 준수사항", "기타 사항", "붙임 및 별지서식"]
    if list(secs) != want:
        raise ValueError(f"원본 장 구성이 다름: {list(secs)}")

    def common(title, lines):
        return {"title": title, "kind": "common", "body": "\n".join(lines)}

    data = {
        "source": "공공기관 정보화 컨설팅 용역 제안요청서(2026)에서 기관·사업 고유 내용을 지운 기본 양식",
        "placeholders": PLACEHOLDERS,
        "chapters": [
            {"title": "사업 개요", "kind": "overview"},
            common("주요 현황", STATUS),
            common("제안요청 내용", REQUEST),
            common("추진체계 및 일정", _schedule(_lines(secs["추진체계 및 일정"]))),
            {"title": "상세 요구사항", "kind": "requirements"},
            common("제안서 작성", _check_lines(_proposal(_lines(secs["제안서 작성"])))),
            *(common(t, _check_lines(_lines(secs[t])))
              for t in ("안내사항 및 제안서 평가", "보안 준수사항", "기타 사항", "붙임 및 별지서식")),
        ],
    }
    body = "\n".join(layout.flat(x) for c in data["chapters"] for x in c.get("body", "").split("\n"))
    # 칸 안의 표('tb')·부분 모양 글은 칸 글을 따로 한 번 더 담으므로 저장할 JSON 전체도 검사
    left = leftovers(body + "\n" + json.dumps(data, ensure_ascii=False))
    return data, left


def dumps(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1)
