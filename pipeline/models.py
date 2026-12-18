"""
정보화사업 동향 DB

- Notice: 공고 1건 (출처별 공고번호·차수 단위). 수집할 때마다 원본 JSON 갱신
- Project: 사업 단위. 사전규격·입찰공고·재공고·변경공고를 하나로 묶어서 센다
- Document: 공고 첨부파일
- Requirement: 제안요청서 요구사항 1행
- Tag: 요구사항 기능 태그 (규칙 버전 기록, 검수 여부)
- Run: 실행 기록 (수집 구간, 성공·실패, 건수)
"""
from django.conf import settings
from django.db import models


class Source(models.TextChoices):
    G2B_BID = "g2b_bid", "나라장터 입찰공고"
    G2B_PRESPEC = "g2b_prespec", "나라장터 사전규격"
    G2B_PLAN = "g2b_plan", "나라장터 발주계획"
    KORAIL_BID = "korail_bid", "한국철도공사 전자조달 입찰공고"
    KORAIL_PRESPEC = "korail_prespec", "한국철도공사 전자조달 사전공개"
    MANUAL = "manual", "직접 등록"


class Project(models.Model):
    key = models.CharField("묶음 키", max_length=300, db_index=True,
                           help_text="기관 + 정규화한 사업명. 재공고·변경공고를 같은 사업으로 묶는 데 사용. "
                                     "매년 같은 이름으로 나오는 갱신 사업은 키가 같아도 기간으로 구분")
    name = models.CharField("사업명", max_length=500)
    org = models.CharField("발주기관", max_length=200, blank=True)
    demand_org = models.CharField("수요기관", max_length=200, blank=True)
    amount = models.BigIntegerField("금액(원)", null=True, blank=True)
    first_seen = models.DateField("최초 확인일", null=True, blank=True,
                                  help_text="집계 기준일. 묶인 공고 중 가장 이른 게시일")
    # 분류 (#3 규칙으로 채움)
    field = models.CharField("분야", max_length=50, blank=True, help_text="주 분야(점수가 가장 높은 하나)")
    fields = models.JSONField("분야 목록", default=list, blank=True, help_text="복수 분야, 점수 높은 순")
    biz_type = models.CharField("사업유형", max_length=50, blank=True)
    org_type = models.CharField("기관유형", max_length=50, blank=True)
    rule_version = models.CharField("분류 규칙 버전", max_length=20, blank=True)
    note = models.TextField("메모", blank=True)
    manual_fields = models.JSONField("직접 고친 칸", default=list, blank=True,
                                     help_text="관리 화면에서 고친 칸(사업명·금액 등). 공고를 다시 받아도 이 칸은 덮어쓰지 않음")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = verbose_name_plural = "사업"
        ordering = ["-first_seen", "name"]

    def __str__(self):
        return self.name


class Notice(models.Model):
    class Status(models.TextChoices):
        COLLECTED = "collected", "수집"
        CLASSIFIED = "classified", "분류"
        DOCS = "docs", "문서 수집"
        PARSED = "parsed", "요구사항 파싱"
        TAGGED = "tagged", "태깅"

    source = models.CharField("출처", max_length=20, choices=Source.choices)
    notice_no = models.CharField("공고번호", max_length=50)
    notice_ord = models.CharField("차수", max_length=10, blank=True, default="")
    prespec_no = models.CharField("사전규격번호", max_length=50, blank=True,
                                  help_text="입찰공고가 가리키는 사전규격. 사업 묶기에 사용")
    project = models.ForeignKey(Project, verbose_name="사업", null=True, blank=True,
                                on_delete=models.SET_NULL, related_name="notices")
    title = models.CharField("공고명", max_length=500)
    org = models.CharField("공고기관", max_length=200, blank=True)
    demand_org = models.CharField("수요기관", max_length=200, blank=True)
    posted = models.DateField("게시일", null=True, blank=True)
    amount = models.BigIntegerField("금액(원)", null=True, blank=True)
    contract_method = models.CharField("계약방법", max_length=100, blank=True)
    tech_ratio = models.CharField("기술평가비율", max_length=10, blank=True)
    price_ratio = models.CharField("가격평가비율", max_length=10, blank=True)
    detail_url = models.URLField("상세 URL", max_length=1000, blank=True)
    raw = models.JSONField("원본", default=dict, blank=True)
    status = models.CharField("처리 상태", max_length=20, choices=Status.choices, default=Status.COLLECTED)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="등록자", null=True, blank=True,
                                    on_delete=models.SET_NULL, help_text="화면에서 직접 등록한 경우")
    docs_checked = models.DateTimeField("첨부 확인", null=True, blank=True,
                                        help_text="첨부(제안요청서) 받기를 마친 시각. 받을 파일이 없었어도 기록")
    first_collected = models.DateTimeField("처음 수집", auto_now_add=True)
    last_collected = models.DateTimeField("마지막 수집", auto_now=True)

    class Meta:
        verbose_name = verbose_name_plural = "공고"
        ordering = ["-posted"]
        constraints = [
            models.UniqueConstraint(fields=["source", "notice_no", "notice_ord"], name="uniq_notice"),
        ]

    def __str__(self):
        ord_ = f"-{self.notice_ord}" if self.notice_ord else ""
        return f"[{self.get_source_display()}] {self.notice_no}{ord_} {self.title}"


class Document(models.Model):
    class Kind(models.TextChoices):
        RFP = "rfp", "제안요청서"
        SPEC = "spec", "과업지시서·용역설계서"
        NOTICE = "notice", "공고문"
        OTHER = "other", "기타"

    notice = models.ForeignKey(Notice, verbose_name="공고", on_delete=models.CASCADE, related_name="documents")
    file_name = models.CharField("파일명", max_length=300)
    kind = models.CharField("종류", max_length=10, choices=Kind.choices, default=Kind.OTHER)
    path = models.CharField("저장 경로", max_length=500, help_text="프로젝트 폴더 기준 상대 경로")
    text_path = models.CharField("텍스트 경로", max_length=500, blank=True)
    text = models.TextField("추출 텍스트", blank=True,
                            help_text="원본 파일은 보안 프로그램이 지울 수 있으므로 텍스트를 DB에 보관")
    layout = models.TextField("표 모양을 살린 텍스트", blank=True,
                              help_text="표를 행·열·병합까지 살린 글 (docs/layout.py). 초안 양식으로 Word 를 만들 때 씀. "
                                        "HWP·HWPX 만, 원본이 있을 때 만듦")
    sha256 = models.CharField(max_length=64, blank=True, db_index=True)
    size = models.BigIntegerField("크기", default=0)
    duplicate_of = models.ForeignKey("self", verbose_name="같은 내용 문서", null=True, blank=True,
                                     on_delete=models.SET_NULL,
                                     help_text="재공고 등으로 내용이 같은 문서. 요구사항은 원본 문서 기준으로 한 번만 센다")
    parsed = models.BooleanField("요구사항 파싱 완료", default=False)

    class Meta:
        verbose_name = verbose_name_plural = "첨부문서"
        constraints = [
            models.UniqueConstraint(fields=["notice", "file_name"], name="uniq_document"),
        ]

    def __str__(self):
        return self.file_name


class Requirement(models.Model):
    document = models.ForeignKey(Document, verbose_name="문서", on_delete=models.CASCADE, related_name="requirements")
    project = models.ForeignKey(Project, verbose_name="사업", on_delete=models.CASCADE, related_name="requirements")
    seq = models.PositiveIntegerField("순서")
    req_id = models.CharField("요구사항 ID", max_length=30)
    category = models.CharField("분류", max_length=100, blank=True)
    name = models.CharField("명칭", max_length=500, blank=True)
    definition = models.TextField("정의", blank=True)
    detail = models.TextField("세부내용", blank=True)
    detail_count = models.PositiveIntegerField("세부항목 수", default=0)
    output = models.TextField("산출정보", blank=True)
    edited = models.BooleanField("직접 고침", default=False,
                                 help_text="관리 화면에서 고친 요구사항. 이 문서는 다시 파싱해도 지우지 않음")

    class Meta:
        verbose_name = verbose_name_plural = "요구사항"
        ordering = ["project", "seq"]
        constraints = [
            models.UniqueConstraint(fields=["document", "seq"], name="uniq_requirement"),
        ]

    def __str__(self):
        return f"{self.req_id} {self.name}"


class Tag(models.Model):
    class Method(models.TextChoices):
        RULE = "rule", "규칙"
        MANUAL = "manual", "수동"

    requirement = models.ForeignKey(Requirement, verbose_name="요구사항", on_delete=models.CASCADE, related_name="tags")
    name = models.CharField("기능 태그", max_length=100)
    method = models.CharField("방식", max_length=10, choices=Method.choices, default=Method.RULE)
    rule_version = models.CharField("규칙 버전", max_length=20, blank=True)
    confidence = models.FloatField("신뢰도", default=1.0)
    reviewed = models.BooleanField("검수 완료", default=False)

    class Meta:
        verbose_name = verbose_name_plural = "기능 태그"
        constraints = [
            models.UniqueConstraint(fields=["requirement", "name"], name="uniq_tag"),
        ]

    def __str__(self):
        return self.name


class Run(models.Model):
    class Status(models.TextChoices):
        RUNNING = "running", "실행 중"
        OK = "ok", "성공"
        PARTIAL = "partial", "일부 실패"
        FAIL = "fail", "실패"

    kind = models.CharField("작업", max_length=30, help_text="weekly / monthly / backfill / import 등")
    source = models.CharField("출처", max_length=20, blank=True)
    window_begin = models.DateField("구간 시작", null=True, blank=True)
    window_end = models.DateField("구간 끝", null=True, blank=True)
    started = models.DateTimeField("시작", auto_now_add=True)
    finished = models.DateTimeField("종료", null=True, blank=True)
    status = models.CharField("결과", max_length=10, choices=Status.choices, default=Status.RUNNING)
    counts = models.JSONField("건수", default=dict, blank=True)
    message = models.TextField("메시지", blank=True)

    class Meta:
        verbose_name = verbose_name_plural = "실행 기록"
        ordering = ["-started"]

    def __str__(self):
        return f"{self.kind} {self.started:%Y-%m-%d %H:%M} {self.get_status_display()}"


class Report(models.Model):
    """월간 동향 리포트. 만든 시점의 계산 결과를 JSON 으로 그대로 보존 (report.py)"""
    month = models.CharField("대상 월", max_length=7, unique=True, help_text="YYYY-MM")
    data = models.JSONField("내용", default=dict)
    generated = models.DateTimeField("생성 시각", auto_now=True)
    generated_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="생성한 사람", null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name="+")
    auto = models.BooleanField("자동 생성", default=False)

    class Meta:
        verbose_name = verbose_name_plural = "월간 리포트"
        ordering = ["-month"]

    def __str__(self):
        return f"{self.month} 리포트"


# ---------------------------------------------------------------- 제안요청서 초안 (작성 도우미)
# 초안에는 우리 기관 내부 정보(현행 문제 등)가 들어가므로 로컬 DB에만 둔다.

class ReqCategory(models.TextChoices):
    ECR = "ECR", "시스템 장비 구성 요구사항"
    SFR = "SFR", "기능 요구사항"
    PER = "PER", "성능 요구사항"
    SIR = "SIR", "인터페이스 요구사항"
    DAR = "DAR", "데이터 요구사항"
    TER = "TER", "테스트 요구사항"
    SER = "SER", "보안 요구사항"
    QUR = "QUR", "품질 요구사항"
    COR = "COR", "제약사항"
    SAR = "SAR", "안전 요구사항"
    PMR = "PMR", "프로젝트 관리 요구사항"
    PSR = "PSR", "프로젝트 지원 요구사항"


class Draft(models.Model):
    title = models.CharField("사업명", max_length=300)
    system = models.CharField("대상 시스템", max_length=100, blank=True, help_text="예: ERP, 그룹웨어, 업무포털")
    biz_type = models.CharField("사업유형", max_length=50, blank=True,
                                help_text="신규 구축·고도화 등. 비슷한 사업을 고르는 기준 (초안 만들기 마법사에서 정함)")
    meta = models.JSONField("기본정보", default=dict, blank=True,
                            help_text="발주기관·사업기간·사업예산·담당자, 추진 배경·사업 목표·사업 범위 등 사업 개요에 들어갈 값")
    template = models.ForeignKey("Document", verbose_name="양식으로 쓴 제안요청서", null=True, blank=True,
                                 on_delete=models.SET_NULL, related_name="+",
                                 help_text="비우면 표준 양식. 이 문서의 목차와 공통 조항(보안·평가 등)을 그대로 씀")
    sections = models.JSONField("목차", default=list, blank=True,
                                help_text="[{title, kind: overview|requirements|keep|guide, body}] 초안을 만들 때 양식에서 떼어 둔 것 "
                                          "(원문이 나중에 바뀌어도 초안은 그대로)")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="작성자", on_delete=models.CASCADE,
                              related_name="drafts")
    memo = models.TextField("메모", blank=True)
    dismissed_gaps = models.JSONField("해당 없음으로 표시한 누락 후보", default=list, blank=True)
    old_names = models.JSONField("양식 문서의 옛 이름", default=list, blank=True,
                                 help_text="[[옛 값, title|org]] 원문 유지 장에서 이 초안의 사업명(title)·발주기관(org)으로 바꿀 값. "
                                           "초안을 만들 때 양식 문서에서 떼어 둠 (양식 문서가 지워져도 남음)")
    name_skips = models.JSONField("이름 바꾸기에서 건너뛴 곳", default=list, blank=True,
                                  help_text="원문 유지 장에서 바꾸지 않기로 한 옛 이름. [장, 줄, 칸(-1: 표 아님), 글자 위치, 옛 값] 은 그 한 곳, "
                                            "글(옛 값)은 그 이름이 나오는 곳 전부")
    style_ref = models.CharField("문체 기준", max_length=300, blank=True,
                                 help_text="이 제안요청서의 말투·고유번호·글머리를 따라 씁니다")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = verbose_name_plural = "제안요청서 초안"
        ordering = ["-updated"]

    def __str__(self):
        return self.title

    def ordered_items(self) -> list:
        """요구사항을 제안요청서 표준 분류 순서(ECR·SFR·PER…, ReqCategory 순)로. DB 정렬은 분류 글자 순이라 따로 정렬"""
        order = {c: i for i, c in enumerate(ReqCategory.values)}
        return sorted(self.items.all(), key=lambda it: (order.get(it.category, 99), it.seq))


class DraftRole(models.TextChoices):
    EDITOR = "editor", "편집자"
    VIEWER = "viewer", "보기 전용"


class DraftMember(models.Model):
    """초안을 같이 쓰는 사람 (작성자 외). 작성자 포함 최대 settings.DRAFT_MAX_PARTICIPANTS명"""
    draft = models.ForeignKey(Draft, verbose_name="초안", on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="사용자", on_delete=models.CASCADE,
                             related_name="shared_drafts")
    role = models.CharField("권한", max_length=10, choices=DraftRole.choices, default=DraftRole.EDITOR)
    added = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = verbose_name_plural = "초안 공유 대상"
        ordering = ["added"]
        constraints = [models.UniqueConstraint(fields=["draft", "user"], name="uniq_draft_member")]

    def __str__(self):
        return f"{self.draft} · {self.user} ({self.get_role_display()})"


class Assist(models.TextChoices):
    """세부내용을 어떻게 채웠는지. 매핑(비슷한 요구사항)이 기본, 못 찾으면 AI 보조 — 그 비율을 재기 위해 저장"""
    SIMILAR = "similar", "비슷한 요구사항에서 가져옴"
    CONVERTED = "converted", "규칙으로 문장 변환"
    AI = "ai", "AI 보조"
    STD = "std", "표준 요구사항 사전"
    MANUAL = "manual", "직접 작성"
    SKELETON = "skeleton", "필수 골격 기본 문구"


# 자동으로 채워 사람이 확인해야 하는 세부내용 출처 (규칙 변환은 사람이 쓴 '하고 싶은 것'을 바꾼 것이라 빼고, 직접 작성도 뺌)
CHECK_ASSIST = ("std", "similar", "ai", "skeleton")


class DraftItem(models.Model):
    draft = models.ForeignKey(Draft, verbose_name="초안", on_delete=models.CASCADE, related_name="items")
    category = models.CharField("분류", max_length=3, choices=ReqCategory.choices, default=ReqCategory.SFR)
    seq = models.PositiveIntegerField("번호", help_text="분류 안에서의 번호 → 고유번호 SFR-001")
    name = models.CharField("요구사항 명칭", max_length=200)
    definition = models.CharField("정의", max_length=500, blank=True)
    # 입력 양식 (자연어)
    problem = models.TextField("현행 문제", blank=True)
    users = models.CharField("사용자", max_length=200, blank=True)
    actions = models.TextField("하고 싶은 것", blank=True, help_text="한 줄에 하나씩. 짧은 구절이나 평소 말투로")
    integrations = models.CharField("연계 대상", max_length=300, blank=True)
    constraints = models.TextField("제약·수치", blank=True, help_text="한 줄에 하나씩")
    # 결과
    suggested_detail = models.TextField("자동 변환 세부내용", blank=True)
    detail = models.TextField("세부내용(최종)", blank=True)
    output = models.CharField("산출정보", max_length=300, blank=True)
    confirmed = models.BooleanField("세부내용 확인함", default=False,
                                    help_text="자동으로 채운 세부내용(사전·비슷한 요구사항·AI)을 사람이 읽고 확인함. "
                                              "확인 전이면 내려받은 Word·PDF·엑셀에 노란색으로 표시")
    assist = models.CharField("세부내용 출처", max_length=10, choices=Assist.choices, blank=True,
                              help_text="저장할 때 기록. 'AI 보조'는 초안 화면에 확인 표시가 붙음")
    # 같이 쓰기: 저장할 때마다 1씩 올라가는 번호(먼저 저장한 사람이 있는지 확인용)와 마지막으로 고친 사람
    rev = models.PositiveIntegerField("수정 번호", default=0)
    last_editor = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="마지막 수정자", null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    @property
    def needs_check(self) -> bool:
        """자동으로 채운 세부내용을 아직 사람이 확인하지 않음 (내려받을 때 노란색)"""
        return bool((self.detail or self.suggested_detail).strip()) and self.assist in CHECK_ASSIST and not self.confirmed

    class Meta:
        verbose_name = verbose_name_plural = "초안 요구사항"
        ordering = ["draft", "category", "seq"]
        constraints = [
            models.UniqueConstraint(fields=["draft", "category", "seq"], name="uniq_draft_item"),
        ]

    @property
    def req_id(self):
        return f"{self.category}-{self.seq:03d}"

    def __str__(self):
        return f"{self.req_id} {self.name}"


class Profile(models.Model):
    """회원 추가 정보. Django 기본 사용자(User)에는 부서 칸이 없어서 따로 둔다 (이름은 User.first_name).
    부서는 선택 사항이라 행이 없어도 된다(부서 없음)."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, verbose_name="사용자", on_delete=models.CASCADE,
                                related_name="profile")
    department = models.CharField("부서", max_length=100, blank=True)
    approved_at = models.DateTimeField("가입 승인 시각", null=True, blank=True,
                                       help_text="비어 있고 비활성이며 로그인한 적 없으면 승인 대기. "
                                                 "승인 후 로그인 전에 정지해도 승인 대기로 돌아가지 않게 따로 기록")

    class Meta:
        verbose_name = verbose_name_plural = "회원 추가 정보"

    def __str__(self):
        return f"{self.user} · {self.department or '부서 없음'}"


class HotTerm(models.Model):
    """업계에서 요즘 자주 나오는 기술 용어 (IT 뉴스 RSS에서 뽑음). 제안요청서에 나오는지 보여 주는 기준"""
    class Status(models.TextChoices):
        AUTO = "auto", "자동"
        APPROVED = "approved", "승인"
        IGNORED = "ignored", "제외"

    name = models.CharField("용어", max_length=100, unique=True)
    aliases = models.CharField("별칭", max_length=300, blank=True, help_text="| 로 구분. 비우면 용어 이름만 찾음")
    articles = models.PositiveIntegerField("기사 수", default=0, help_text="마지막 수집 때 이 용어가 나온 기사 수")
    last_seen = models.DateField("마지막 확인일", null=True, blank=True)
    status = models.CharField("상태", max_length=10, choices=Status.choices, default=Status.AUTO,
                              help_text="잡음이면 '제외'. 제외한 용어는 다시 수집해도 살아나지 않음")
    definition = models.TextField("설명", blank=True, help_text="이 용어가 무엇인지 한두 문장. 리포트 워드클라우드·용어 화면에 보임")
    definition_by = models.CharField("설명 출처", max_length=10, blank=True,
                                     help_text="manual=사람이 씀, ai=로컬 AI 초안(기사 근거), builtin=기본 설명")
    search = models.CharField("뉴스 검색어", max_length=100, blank=True,
                              help_text="Google 뉴스에서 이 용어 기사를 모을 때 쓸 검색어 (비우면 용어 이름). '승인' 용어만 검색함")
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = verbose_name_plural = "업계 동향 용어"
        ordering = ["-articles", "name"]

    def __str__(self):
        return self.name


class PolicyIgnore(models.Model):
    """리포트 '제도·지침 변화' 표에서 관리자가 '제외'한 잡음 묶음의 기사 (기사·보고서 링크 하나에 한 줄).
    다시 계산해도 이 링크들은 빼고 묶는다. 같은 묶음은 rep(제외할 때 대표 링크)로 모아 한꺼번에 되돌림"""
    link = models.CharField("기사 링크", max_length=1000, unique=True)
    rep = models.CharField("묶음 대표 링크", max_length=1000, db_index=True)
    title = models.CharField("묶음 대표 제목", max_length=500)
    month = models.CharField("리포트 월", max_length=7, db_index=True, help_text="YYYY-MM")
    by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="제외한 사람", null=True, blank=True,
                           on_delete=models.SET_NULL, related_name="+")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = verbose_name_plural = "제도·지침 변화 제외"
        ordering = ["-created"]

    def __str__(self):
        return f"{self.month} {self.title}"


class NewsArticle(models.Model):
    """IT 뉴스 기사 (RSS·Google 뉴스 검색). 업계 동향 용어를 뽑고, 리포트 워드클라우드·용어 설명의 근거 기사로 쓴다.
    같은 기사는 링크나 제목(띄어쓰기·꼬리 언론사 이름 무시)이 같으면 한 번만 저장한다 (news.title_key)."""
    title = models.CharField("제목", max_length=500)
    desc = models.TextField("요약", blank=True)
    link = models.CharField("링크", max_length=1000, unique=True)
    title_key = models.CharField(max_length=500, db_index=True)
    source = models.CharField("수집처", max_length=50, help_text="RSS 피드 이름 또는 'Google 뉴스'")
    press = models.CharField("언론사", max_length=100, blank=True)
    query = models.CharField("검색어", max_length=100, blank=True, help_text="Google 뉴스 검색으로 모은 기사의 검색어")
    day = models.DateField("기사 날짜", db_index=True, help_text="기사 날짜를 알 수 없으면 수집한 날")
    fetched = models.DateTimeField("수집 시각", auto_now_add=True)

    class Meta:
        verbose_name = verbose_name_plural = "뉴스 기사"
        ordering = ["-day", "-id"]

    def __str__(self):
        return self.title


class OrgReport(models.Model):
    """ICT 유관기관 보고서 (ITFIND RSS: IITP 간행물·유관기관 동향·분석 리포트). 리포트 1부 용어의 근거 자료로 붙인다.
    뉴스 기사(NewsArticle)와 따로 둔다: 요약이 길고 용어가 많아 워드클라우드 기사 수·용어 뽑기에 섞이면 안 됨 (sources.itfind)"""
    identifier = models.CharField("ITFIND 번호", max_length=40, unique=True, help_text="예: 02-001-261211-000001")
    title = models.CharField("제목", max_length=500)
    desc = models.TextField("요약", blank=True)
    publisher = models.CharField("발행 기관", max_length=100, blank=True)
    kind = models.CharField("종류", max_length=20, help_text="periodical=IITP 간행물, trend=유관기관 동향, analysis=분석 리포트")
    link = models.CharField("원문 링크", max_length=1000, help_text="외부 원문 페이지가 있으면 그 주소, 없으면 ITFIND 파일")
    day = models.DateField("발행일", db_index=True)
    fetched = models.DateTimeField("수집 시각", auto_now_add=True)

    class Meta:
        verbose_name = verbose_name_plural = "유관기관 보고서"
        ordering = ["-day", "-id"]

    def __str__(self):
        return self.title


class StdRequirement(models.Model):
    """표준 요구사항 사전 (stdreq): 분야마다, 여러 제안요청서에 나오는 같은 요구사항의 세부내용을 모아 많은 기관에 공통인 항목만 남김.
    manage.py build_std_reqs 로 만들고, 사람이 검토하면 status=reviewed (다시 만들어도 검토한 글은 바꾸지 않음).
    drafted: Claude 가 철도공사 제안요청서 문체로 정리했지만 사람이 아직 확인하지 않은 것 (글은 유지, 검토 대상에는 남음)"""

    class Status(models.TextChoices):
        AUTO = "auto", "자동 생성"
        DRAFTED = "drafted", "Claude 정리(확인 전)"   # 사람이 아직 안 봄. 다시 만들어도 글은 그대로
        REVIEWED = "reviewed", "검토 완료"
        HIDDEN = "hidden", "쓰지 않음"

    field = models.CharField("분야", max_length=50, help_text="ERP·경영지원·업무포털, 동향 요구사항은 '동향'")
    theme = models.CharField("동향 주제", max_length=50, blank=True, help_text="동향 요구사항만: 생성형 AI 등")
    key = models.CharField("묶음 키", max_length=300, help_text="gaps 명칭 묶음의 대표 (정규화한 명칭)")
    category = models.CharField("분류", max_length=3, choices=ReqCategory.choices, default=ReqCategory.SFR)
    name = models.CharField("요구사항 명칭", max_length=200)
    definition = models.CharField("정의", max_length=500, blank=True)
    items = models.JSONField("세부 항목", default=list, blank=True,
                             help_text="[{text, n(기관 수), share, common(공통/선택), level(0 항목, 1 하위), pos}]")
    outputs = models.JSONField("산출물", default=list, blank=True)
    n_projects = models.PositiveIntegerField("나오는 사업 수", default=0)
    n_orgs = models.PositiveIntegerField("나오는 기관 수", default=0)
    n_with_detail = models.PositiveIntegerField("세부내용이 있는 기관 수", default=0)
    pool_n = models.PositiveIntegerField("분야 사업 수", default=0)
    trend = models.JSONField("반기별 비율", default=dict, blank=True, help_text="{'2025H1': 사업 비율, …}")
    rising = models.BooleanField("늘어나는 요구사항", default=False)
    status = models.CharField("상태", max_length=10, choices=Status.choices, default=Status.AUTO)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="검토한 사람", null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="+")
    reviewed_at = models.DateTimeField("검토 시각", null=True, blank=True)
    built = models.DateTimeField("만든 시각", auto_now=True)

    class Meta:
        verbose_name = "표준 요구사항"
        verbose_name_plural = "표준 요구사항 사전"
        constraints = [models.UniqueConstraint(fields=["field", "key"], name="uniq_stdreq_field_key")]
        ordering = ["field", "-n_orgs", "name"]

    def __str__(self):
        return f"[{self.field}] {self.name}"
