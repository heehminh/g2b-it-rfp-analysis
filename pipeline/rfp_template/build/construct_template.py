"""구축 양식(construct.json) 만들기: 공공기관 업무시스템 통합 구축 용역 제안요청서(HWPX, 2026) → 마법사 '표준 양식(구축)'.

신규 구축·고도화·유지보수·운영 사업은 이 양식, ISP·컨설팅 사업은 컨설팅 양식(main.json, main_template.py).
원본은 담당자 실명·직통 번호가 있어 저장소에 넣지 않고 로컬 99_참고자료/기본양식_원본/구축_제안요청서.hwpx.src 에 둔다.
원본은 철도공사 전자조달에서 다시 받을 수 있다: manage.py korail_fetch --bid 9255692-00 (03_3제안요청서.hwpx)

컨설팅 양식과 장 구성이 같아 만드는 방법도 같다 (main_template 의 함수를 그대로 씀). 다른 점:
- Ⅱ 주요 현황: 원본처럼 '대상 시스템 목록' 절을 앞에 두고, 현황·문제점·개선방향·기대효과 안내
- Ⅲ 제안요청 내용: 과업을 '□ 목표 → ◦ 과업 → - 세부' 로 적는 원본 형식 안내
- Ⅳ 추진체계 및 일정: 조직도는 빼고, 월별 일정표(M ~ M+5, 단계별 막대)는 예시로 남김
- 실적 기준 '유사분야 실적(소프트웨어개발 실적만 인정) : …' 처럼 괄호가 붙은 꼴도 '[작성 필요]'로
"""
import json
import re

from pipeline import rfpdoc
from pipeline.docs import layout
from pipeline.docs.layout import PREFIX
from pipeline.rfp_template.build import main_template as mt
from pipeline.rfp_template.build import people

SOURCE_SHA256 = "32fcbfc1c4d548117db842854a392561fff533b505d2f96b1a6400ffad08b739"
SOURCE_LABEL = "공공기관 업무시스템 통합 구축 용역 제안요청서(2026)에서 기관·사업 고유 내용을 지운 기본 양식"

# 원본 기관·사업 흔적 (정규식). 컨설팅 양식의 것 + 이 사업의 시스템·부서·금액
LEFTOVERS = tuple(w for w in mt.LEFTOVERS if w not in ("ERP", "SAP", "KOVIS", "통합운영")) + (
    "업무지원시스템", "업무지원 웹시스템", "인장날인", "434,550,000", "인재본부", "기획조정본부", "IT운영센터", "MariaDB")
PERSON_SHA256 = mt.PERSON_SHA256 | {
    "5c9c0e8b38424c2e75ec71120ae4bc0f41c6b04b66c642204a929708a19e2d58",   # 원본 담당자 메일 아이디
}

STATUS = [
    "가. 대상 시스템 목록",
    "[작성 필요: 구축·통합 대상 시스템을 표로 정리합니다 — 시스템명(운영 시작 연월) | 구축 개요 및 주요 기능 | 비고(DBMS·WAS 등 SW 와 버전, 서버)]",
    "나. 현황 및 문제점",
    "□ 현 황",
    "[작성 필요: 대상 시스템·업무의 현재 모습(구축 경위, 사용자·사용부서 수, 데이터 규모, 연계 시스템 등)을 '◦' 로 적습니다]",
    "□ 문제점",
    "[작성 필요: 문제점을 '◦ 설명' 으로 적고, 근거 수치는 아래 '* ' 줄로 붙입니다 (예: * CPU 평균 사용률 90%, 기능 수정에 2주 이상)]",
    "다. 개선방향",
    "[작성 필요: 문제점별 개선 방향을 '◦' 로 적습니다]",
    "라. 기대효과",
    "[작성 필요: 사업으로 얻는 효과를 '◦' 로 적습니다. 가능하면 측정할 수 있게 적습니다]",
]
REQUEST = [
    "가. 사업개요",
    "◦ (사 업 명) {사업명}",
    "◦ (사업기간) {사업기간}",
    "◦ (사 업 비) {사업예산}",
    "◦ (계약방법) {계약방식}",
    "나. 제안요청 내용",
    "[작성 필요: 사업 목표마다 '□ 목표' 를 두고, 그 아래 '◦ 과업' 과 '- 세부 과업' 을 적습니다. "
    "도입할 장비·SW 가 있으면 '◦ 운영 하드웨어 및 소프트웨어 도입' 아래 종류와 수량을 적습니다. "
    "요구사항별 상세 내용은 '상세 요구사항' 장에 있습니다]",
]
_RESULT = re.compile(r"(동등이상 실적|유사분야 실적)(\([^)]*\))?\s*:\s*.*")


def norm(s: str) -> str:
    s = mt.norm(s)
    return _RESULT.sub(r"\1\2 : [작성 필요: 인정할 실적]", s)


def _lines(body: str) -> list[str]:
    return [layout.map_text(x, norm) for x in body.split("\n") if x.strip()]


def _schedule(lines: list[str]) -> list[str]:
    """Ⅳ: 조직도(옛 사업 부서)는 빼고 안내, 월별 일정표는 예시로 남김"""
    i = next(i for i, x in enumerate(lines) if x.startswith(PREFIX) and "월별 일정" in layout.flat(x))
    note = next(x for x in lines if x.startswith("※ 상기 일정은 예시"))
    return ["가. 추진체계",
            "[작성 필요: 발주기관(사업총괄·사용부서·운영부서)과 사업자의 추진 조직과 역할을 표로 적습니다]",
            "나. 추진일정", "◦ 사업 진행 : {사업기간}", lines[i], note]


def leftovers(body: str) -> dict:
    found = {w: n for w in LEFTOVERS if (n := len(re.findall(w, body)))}
    if n := people.hits(body, PERSON_SHA256):
        found["담당자 이름"] = n
    return found


def build(text: str) -> tuple[dict, dict[str, int]]:
    """원본 HWPX 의 표 모양 글 → (construct.json 내용, 남은 원본 흔적 {패턴: 개수} — 모두 0 이어야 함)"""
    secs = {s["title"]: s["body"] for s in rfpdoc.outline(text)}
    want = ["사업 개요", "주요 현황", "제안요청 내용", "추진체계 및 일정", "상세 요구사항", "제안서 작성",
            "안내사항 및 제안서 평가", "보안 준수사항", "기타 사항", "붙임 및 별지서식"]
    if list(secs) != want:
        raise ValueError(f"원본 장 구성이 다름: {list(secs)}")

    def common(title, lines):
        return {"title": title, "kind": "common", "body": "\n".join(lines)}

    data = {
        "source": SOURCE_LABEL,
        "placeholders": mt.PLACEHOLDERS,
        "chapters": [
            {"title": "사업 개요", "kind": "overview"},
            common("주요 현황", STATUS),
            common("제안요청 내용", REQUEST),
            common("추진체계 및 일정", _schedule(_lines(secs["추진체계 및 일정"]))),
            {"title": "상세 요구사항", "kind": "requirements"},
            common("제안서 작성", mt._check_lines(mt._proposal(_lines(secs["제안서 작성"])))),
            *(common(t, mt._check_lines(_lines(secs[t])))
              for t in ("안내사항 및 제안서 평가", "보안 준수사항", "기타 사항", "붙임 및 별지서식")),
        ],
    }
    body = "\n".join(layout.flat(x) for c in data["chapters"] for x in c.get("body", "").split("\n"))
    left = leftovers(body + "\n" + json.dumps(data, ensure_ascii=False))
    return data, left
