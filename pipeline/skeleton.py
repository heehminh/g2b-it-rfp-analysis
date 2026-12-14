"""사업유형별 필수 골격: 그 사업유형이면 어느 기관이든 있어야 할 요구사항 (2026-12-14, 예시 초안 8번 검토 의견).

마법사의 후보는 '비슷한 사업에 많이 나오는 것'이라, 비교 사업이 적거나 명칭이 제각각이면 데이터 이관·접근통제·
개인정보 암호화·응답시간 같은 기본 요구사항이 빠짐(초안 8번: 연계·성능 0건, 보안은 수행사 보안관리 지침 1건뿐).

- 주제마다 '있다'고 볼 글 모양(pattern)과 찾을 분류(cats). 초안 요구사항(명칭·정의·세부내용)에서 찾음.
- 없으면 마법사가 후보 중 맞는 것을 체크하고, 후보에도 없으면 아래 기본 문구로 새 요구사항을 넣음 (출처 '필수 골격', 확인 전 노란색).
- 기본 문구는 철도공사 제안요청서 문체('~하여야 함'). 기관이 정할 값은 '[발주기관 확정 필요: …]' — 초안 점검이 자리표시로 잡음.
  표준 요구사항 사전은 쓰지 않음: 이 주제들을 이름으로 찾으면 엉뚱한 항목이 걸림('현황 분석' → '데이터 설계', '응답시간' → '오류 응답시간').
"""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Topic:
    key: str
    category: str
    name: str
    pattern: str | None           # None: 그 분류 요구사항이 하나라도 있으면 있음
    lines: tuple                  # (수준, 글) 수준 0 = 글머리, 1 = 하위
    cats: tuple = ()              # 찾을 분류. 비우면 category 만
    output: str = ""

    def search_cats(self) -> tuple:
        return self.cats or (self.category,)

    def matches(self, text: str) -> bool:
        return self.pattern is None or bool(re.search(self.pattern, text))


T = Topic
_MIGRATION = T("migration", "DAR", "데이터 이관", r"이관|데이터\s*전환|마이그레이션", (
    (0, "기존 시스템의 데이터를 목표 시스템으로 이관하는 계획을 수립하여 발주기관 승인을 받아야 함"),
    (1, "이관 대상: [발주기관 확정 필요: 이관 대상 시스템·기간(예: 최근 N년)]"),
    (1, "현행·목표 데이터 매핑 정의서, 데이터 정제 규칙, 이관 일정·절차를 포함하여야 함"),
    (0, "본 이관 전 모의 이관을 3회 이상 실시하고 결과를 보고하여야 함"),
    (0, "이관 후 건수·금액 대사 등으로 정합성을 검증하고 검증 결과서를 제출하여야 함"),
    (0, "이관 실패 시 원래 상태로 되돌리는 절차를 마련하여야 함"),
), ("DAR", "PSR", "TER", "SFR"), "데이터이관계획서, 데이터이관결과서")
_ACCESS = T("access", "SER", "접근통제 및 인증", r"접근\s*통제|접근\s*권한|사용자\s*인증|권한\s*관리|비밀번호", (
    (0, "사용자 역할에 따라 메뉴·데이터 접근 권한을 부여하고 권한 변경 이력을 관리하여야 함"),
    (0, "관리자 등 중요 권한은 2단계 인증을 적용하여야 함"),
    (0, "비밀번호 작성 규칙, 로그인 실패 횟수 제한, 일정 시간 미사용 시 자동 로그아웃 기능을 제공하여야 함"),
    (0, "접속 기록(사용자, 일시, 접속지, 수행 업무)을 남기고 [발주기관 확정 필요: 보관 기간] 이상 보관하여야 함"),
), (), "보안점검 결과서")
_PRIVACY = T("privacy", "SER", "개인정보 보호", r"개인\s*정보|암호화|마스킹", (
    (0, "「개인정보 보호법」 및 같은 법 시행령, 개인정보의 안전성 확보조치 기준을 준수하여야 함"),
    (0, "고유식별정보·계좌번호·비밀번호 등은 저장 및 전송 시 암호화하여야 함"),
    (0, "화면·출력물의 개인정보는 업무에 필요한 범위 외에는 마스킹하여 표시하여야 함"),
    (0, "개인정보 조회·변경·출력 이력을 남기고 점검할 수 있는 기능을 제공하여야 함"),
), (), "보안점검 결과서")
_SECURE_CODE = T("secure_code", "SER", "시큐어코딩 및 보안약점 진단", r"시큐어\s*코딩|보안\s*약점|취약점|취약성", (
    (0, "행정안전부 「소프트웨어 개발보안 가이드」에 따라 개발하여야 함"),
    (0, "시스템 개통 전 소프트웨어 보안약점 진단을 실시하고 발견된 보안약점을 모두 조치하여야 함"),
    (0, "웹 취약점 점검을 실시하고 조치 결과를 발주기관에 제출하여야 함"),
), (), "보안약점 진단 결과서")
# '오류 응답시간'(오류가 났을 때 알리는 시간)은 화면 응답시간이 아님
_RESPONSE = T("response", "PER", "응답시간", r"(?<!오류)(?<!오류 )응답\s*(?:시간|속도)|처리\s*시간", (
    (0, "일반 조회·등록 화면은 3초 이내에 응답하여야 함"),
    (0, "대량 조회·보고서·배치 처리 시간 기준은 [발주기관 확정 필요: 대상 업무별 기준 시간]을 충족하여야 함"),
    (0, "응답시간은 측정 조건(동시 사용자 수, 데이터 건수, 네트워크 환경)을 정하여 성능시험으로 확인하여야 함"),
), (), "성능시험 결과서")
_CONCURRENT = T("concurrent", "PER", "동시 사용자 및 처리량", r"동시\s*(?:사용자|접속|처리)|처리량|부하", (
    (0, "동시 접속 사용자 [발주기관 확정 필요: 동시 접속 사용자 수]명에서 응답시간 기준을 충족하여야 함"),
    (0, "월말·연말 결산 등 업무가 몰리는 시기를 가정한 부하 시험을 실시하고 결과를 보고하여야 함"),
), (), "성능시험 결과서")
_INTERFACE = T("interface", "SIR", "시스템 연계", None, (
    (0, "연계 대상 시스템별 연계 방식(API, DB, 파일 등), 주기, 데이터 항목을 정의하여 인터페이스 정의서를 작성하여야 함"),
    (1, "연계 대상: [발주기관 확정 필요: 내부·외부 연계 시스템 목록]"),
    (0, "연계 오류 시 재전송 및 오류 알림 기능을 제공하여야 함"),
    (0, "연계 처리 이력(일시, 건수, 결과)을 남기고 조회할 수 있어야 함"),
), (), "인터페이스 정의서")
_ACCESSIBILITY = T("accessibility", "QUR", "웹 접근성 및 호환성", r"접근성|호환성|브라우저", (
    (0, "「한국형 웹 콘텐츠 접근성 지침」을 준수하여야 함"),
    (0, "주요 웹 브라우저(Chrome, Edge 등)에서 같은 기능과 화면을 제공하여야 하며 ActiveX 등 비표준 기술을 사용하지 않아야 함"),
), ("QUR", "COR", "ECR"), "품질관리결과보고서")
_TEST = T("test", "TER", "테스트", None, (
    (0, "단위·통합·인수 테스트 계획을 수립하고 요구사항별 테스트 시나리오를 작성하여야 함"),
    (0, "테스트 결과 발견된 결함은 해소될 때까지 수정·재테스트하고 이력을 관리하여야 함"),
), (), "시스템테스트 결과서")
_EDUCATION = T("education", "PSR", "교육", r"교육", (
    (0, "사용자·운영자 교육 계획을 수립하여 발주기관 승인을 받고 교육을 실시하여야 함"),
    (0, "교육 교재와 사용자·운영자 매뉴얼을 제공하여야 함"),
), (), "교육계획서, 교육결과서")
_WARRANTY = T("warranty", "PSR", "하자보수", r"하자", (
    (0, "검수 완료일로부터 12개월 동안 무상 하자보수를 하여야 함"),
    (0, "장애 접수 후 [발주기관 확정 필요: 도착·복구 시간] 이내에 조치하고 결과를 보고하여야 함"),
), (), "하자보수 계획서")
_PROJECT = T("project", "PMR", "프로젝트 관리", None, (
    (0, "사업수행계획서에 수행 조직, 일정, 보고 체계, 위험 관리 방안을 포함하여 착수 시 제출하여야 함"),
    (0, "주간·월간 보고와 단계별 보고를 하여야 함"),
), (), "사업수행계획서")
_INCIDENT = T("incident", "PSR", "장애 대응", r"장애|SLA|서비스\s*수준", (
    (0, "장애 접수 후 [발주기관 확정 필요: 도착·복구 시간] 이내에 조치하고 장애 보고서를 제출하여야 함"),
    (0, "장애 유형별 대응 절차와 비상 연락 체계를 마련하여야 함"),
), ("PSR", "PMR", "SFR", "SER"), "장애처리 보고서")
_INSPECTION = T("inspection", "PSR", "정기 점검", r"정기\s*점검|예방\s*점검|점검", (
    (0, "[발주기관 확정 필요: 점검 주기]마다 시스템 정기 점검을 실시하고 점검 결과를 보고하여야 함"),
    (0, "점검 결과 발견된 문제는 조치 계획을 세워 처리하여야 함"),
), ("PSR", "PMR", "SFR"), "정기점검 보고서")
_BACKUP = T("backup", "SER", "백업 및 복구", r"백업|복구", (
    (0, "데이터 백업 주기·보관 기간을 정하여 백업하고 복구 시험을 [발주기관 확정 필요: 복구 시험 주기] 실시하여야 함"),
), ("SER", "PSR", "SFR", "ECR"), "백업·복구 결과서")
_ASIS = T("asis", "SFR", "현황 분석", r"현황\s*분석|현행|As-?Is", (
    (0, "현행 업무·정보시스템·데이터 현황을 분석하여 문제점과 개선 과제를 도출하여야 함"),
), ("SFR", "PMR", "COR"), "현황분석 보고서")
_TOBE = T("tobe", "SFR", "목표 모델 수립", r"목표\s*(?:모델|시스템)|To-?Be|미래\s*모델", (
    (0, "업무·정보시스템·데이터 목표 모델을 수립하여야 함"),
), ("SFR", "PMR", "COR"), "목표모델 정의서")
_ROADMAP = T("roadmap", "SFR", "이행 계획 및 예산 산정", r"이행\s*계획|로드맵|소요\s*예산|예산\s*산정|대가\s*산정", (
    (0, "단계별 이행 계획과 사업별 소요 예산을 산정하여야 함"),
    (1, "소요 예산은 「SW사업 대가산정 가이드」에 따라 근거를 제시하여야 함"),
), ("SFR", "PMR", "COR"), "이행계획서")

BUILD = (_MIGRATION, _INTERFACE, _ACCESS, _PRIVACY, _SECURE_CODE, _RESPONSE, _CONCURRENT, _ACCESSIBILITY, _TEST,
         _PROJECT, _EDUCATION, _WARRANTY)
SKELETON = {
    "신규 구축": BUILD,
    "고도화": BUILD,
    "유지보수·운영": (_INCIDENT, _INSPECTION, _BACKUP, _ACCESS, _PRIVACY, _SECURE_CODE, _PROJECT),
    "ISP·컨설팅": (_ASIS, _TOBE, _ROADMAP, _PRIVACY, _PROJECT),
}
TOPICS = {t.key: t for ts in SKELETON.values() for t in ts}


def topics(biz_type: str) -> tuple:
    return SKELETON.get(biz_type, ())


def detail(topic: Topic, profile=None, values=None) -> str:
    """기본 문구. values: 성능·보안 고르기 칸에서 정한 값 (Draft.meta["params"], reqparams) — 정한 칸만 문구에 넣음"""
    from . import reqparams
    bullet, sub = (profile.bullet, profile.sub_bullet) if profile else ("○", "-")
    lines = reqparams.apply(topic.key, topic.lines, values)
    return "\n".join(f"  {sub} {t}" if lv else f"{bullet} {t}" for lv, t in lines)


def _text(it) -> str:
    return " ".join([it.name or "", it.definition or "", it.detail or it.suggested_detail or ""])


def missing(biz_type: str, items) -> list[Topic]:
    """초안 요구사항에 없는 필수 골격 주제"""
    items = list(items)
    out = []
    for t in topics(biz_type):
        if not any(it.category in t.search_cats() and t.matches(_text(it)) for it in items):
            out.append(t)
    return out


def apply_to_candidates(biz_type: str, groups: list, wanted: list) -> list[Topic]:
    """마법사 후보에 필수 골격 반영: 체크된 후보에 없으면 맞는 후보를 체크(must 표시), 후보에도 없으면 새로 넣을 주제로 돌려줌.
    고르지 않은 분류의 주제는 건너뜀 (사용자가 뺀 분류). 후보는 명칭만 봄"""
    rows = [r for _, _, rs in groups for r in rs]
    new = []
    for t in topics(biz_type):
        if t.category not in wanted:
            continue
        cats = t.search_cats()
        if any(r["checked"] and r["category"] in cats and t.matches(r["name"]) for r in rows):
            continue
        hit = next((r for r in rows if r["category"] in cats and t.pattern and t.matches(r["name"])), None)
        if hit:
            hit["checked"] = hit["must"] = True
            hit["more"] = False
        else:
            new.append(t)
    return new
