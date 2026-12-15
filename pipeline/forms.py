from pathlib import Path

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.core.validators import RegexValidator
from django.conf import settings

from . import infopick, style
from .classify.rules import DRAFT_FIELDS
from .models import Document, Draft, DraftItem, Profile, Project, ReqCategory, Requirement, Source

User = get_user_model()

EMP_NO_LENGTH = 6
EMP_NO_RULE = RegexValidator(rf"^[0-9]{{{EMP_NO_LENGTH}}}\Z", f"사번은 숫자 {EMP_NO_LENGTH}자리로 입력해 주세요.")


def employee_number_field(field) -> None:
    """사번 입력칸을 숫자 6자리로: 서버 검사 + 브라우저 입력 제한(숫자 키패드, 6자까지)"""
    field.validators.append(EMP_NO_RULE)
    field.max_length = EMP_NO_LENGTH
    field.widget.attrs.update({"maxlength": EMP_NO_LENGTH, "inputmode": "numeric", "pattern": rf"[0-9]{{{EMP_NO_LENGTH}}}",
                               "autocomplete": "username", "title": f"숫자 {EMP_NO_LENGTH}자리", "data-counter": "1"})


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput())
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single = super().clean
        files = data if isinstance(data, (list, tuple)) else [data]
        return [single(f, initial) for f in files if f]


SOURCE_CHOICES = [("", "자동 판별 (공고번호 형식으로)")] + [
    (v, l) for v, l in Source.choices if v != Source.G2B_PLAN]


class UploadForm(forms.Form):
    title = forms.CharField(label="사업명", max_length=300)
    org = forms.CharField(label="발주기관", max_length=200)
    demand_org = forms.CharField(label="수요기관", max_length=200, required=False, help_text="발주기관과 같으면 비워 두세요")
    posted = forms.DateField(label="공고일", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    amount = forms.IntegerField(label="금액(원)", required=False, min_value=0)
    notice_no = forms.CharField(label="공고번호", max_length=50, required=False,
                                help_text="예: R26BK01800429 (나라장터), 9255692-00 (한국철도공사). "
                                          "적어 두면 나중에 같은 공고를 자동 수집해도 중복되지 않습니다")
    source = forms.ChoiceField(label="출처", choices=SOURCE_CHOICES, required=False)
    detail_url = forms.URLField(label="원문 링크", required=False, max_length=1000)
    files = MultipleFileField(label="파일 (HWP·HWPX·PDF)")
    rfp_files = forms.CharField(label="제안요청서 파일", required=False, widget=forms.HiddenInput)

    def clean_files(self):
        files = self.cleaned_data["files"]
        if not files:
            raise forms.ValidationError("파일을 하나 이상 올려 주세요.")
        if len(files) > 10:
            raise forms.ValidationError("한 번에 10개까지 올릴 수 있습니다.")
        limit = settings.UPLOAD_MAX_MB * 1024 * 1024
        for f in files:
            ext = Path(f.name).suffix.lower()
            if ext not in settings.UPLOAD_EXTENSIONS:
                raise forms.ValidationError(f"{f.name}: HWP·HWPX·PDF 파일만 올릴 수 있습니다.")
            if f.size > limit:
                raise forms.ValidationError(f"{f.name}: 파일 1개는 {settings.UPLOAD_MAX_MB}MB 이하여야 합니다.")
        return files


class SearchForm(forms.Form):
    MODES = [("req", "요구사항"), ("text", "제안요청서 원문")]
    q = forms.CharField(label="검색어", required=False)
    mode = forms.ChoiceField(label="검색 대상", choices=MODES, required=False, initial="req")
    category = forms.CharField(label="분류(ID 앞 3글자)", required=False, max_length=3)


class StyleChoiceField(forms.ChoiceField):
    """문체 기준 선택 (DB에 있는 제안요청서로 목록을 만듦)"""
    def __init__(self, **kwargs):
        kwargs.setdefault("label", "문체 기준")
        kwargs.setdefault("required", False)
        super().__init__(choices=style.choices, **kwargs)

    def valid_value(self, value):
        return not value or value.startswith(("org:", "notice:"))


def add_param_fields(form, initial: dict | None = None):
    """고르기 칸 (reqparams) 값을 받는 숨은 칸. 화면에선 _wizard_params.html 이 라디오·체크·입력 칸으로 그림.
    initial: 저장된 값 {키: 값} (초안 정보 수정) — 여럿 고르는 칸은 ', ' 로 나눠 체크로"""
    from . import reqparams
    for p in reqparams.PARAMS:
        form.fields[f"param_{p.key}"] = (FreeMultipleField(required=False, widget=forms.MultipleHiddenInput) if p.multi
                                         else forms.CharField(required=False, max_length=100, widget=forms.HiddenInput))
        form.fields[f"param_{p.key}_text"] = forms.CharField(required=False, max_length=300, widget=forms.HiddenInput)
        v = (initial or {}).get(p.key)
        if v:
            form.initial[f"param_{p.key}"] = [x.strip() for x in v.split(",") if x.strip()] if p.multi else v


class DraftForm(forms.ModelForm):
    style_ref = StyleChoiceField(help_text="이 제안요청서의 말투·고유번호·글머리를 따라 씁니다")

    class Meta:
        model = Draft
        fields = ["title", "system", "biz_type", "style_ref", "memo"]
        widgets = {"memo": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        import copy
        super().__init__(*args, **kwargs)
        # 표지에 들어갈 기본정보 (Draft.meta): 마법사 2단계와 같은 칸
        meta = self.instance.meta or {}
        for name in META_FIELDS:
            self.fields[name] = copy.deepcopy(WizardInfoForm.base_fields[name])
            self.initial.setdefault(name, meta.get(name, ""))
        biz = ["", *[c for c, _ in WizardTypeForm.base_fields["biz_type"].choices]]
        cur_biz = self.instance.biz_type
        if cur_biz and cur_biz not in biz:
            biz.append(cur_biz)
        self.fields["biz_type"] = forms.ChoiceField(label="사업유형", required=False,
                                                    choices=[(b, b or "선택 안 함") for b in biz],
                                                    help_text="빠진 요구사항 점검에서 같은 유형 사업과 비교합니다")
        if not self.instance.pk:
            self.initial.setdefault("style_ref", settings.STYLE_REF)
        # 대상 시스템은 ERP·업무포털·경영지원 중에서 고른다 (예전에 다른 값으로 만든 초안은 그 값도 남겨 둠)
        choices = [(f, f) for f in DRAFT_FIELDS]
        cur = self.instance.system
        if cur and cur not in DRAFT_FIELDS:
            choices.append((cur, f"{cur} (예전 값)"))
        self.fields["system"] = forms.ChoiceField(label="대상 시스템", choices=[("", "선택")] + choices,
                                                  help_text="초안은 ERP, 업무포털, 경영지원만 작성합니다")
        # 마법사 4단계 고르기 칸에서 정한 값 (Draft.meta["params"]) — 고치면 필수 골격 요구사항을 다시 씀 (views.draft_edit)
        add_param_fields(self, meta.get("params"))
        order = ["title", "system", "biz_type", *META_FIELDS, "style_ref", "memo"]
        self.order_fields(order)

    def save(self, commit=True):
        d = super().save(commit=False)
        meta = dict(d.meta or {})
        for name in META_FIELDS:
            v = (self.cleaned_data.get(name) or "").strip()
            if v:
                meta[name] = v
            else:
                meta.pop(name, None)
        from . import reqparams
        params = reqparams.picked(self.cleaned_data)
        if params:
            meta["params"] = params
        else:
            meta.pop("params", None)
        d.meta = meta
        if commit:
            d.save()
        return d


# ---------------------------------------------------------------- 초안 만들기 마법사 (단계마다 폼 하나)

# Draft.meta 에 저장. 앞은 표지·기본 정보, 뒤는 사업 개요의 절 (입력한 글을 고치지 않고 그대로 넣음)
META_FIELDS = ["org", "period", "budget", "contract_method", "manager_dept", "manager_name", "manager_contact",
               "background", "goal", "scope", "schedule", "effect"]
_AREA = {"rows": 4}


class WizardTypeForm(forms.Form):
    system = forms.ChoiceField(label="대상 시스템", choices=[(f, f) for f in DRAFT_FIELDS], widget=forms.RadioSelect)
    biz_type = forms.ChoiceField(label="사업유형", widget=forms.RadioSelect,
                                 choices=[(b, b) for b in ("신규 구축", "고도화", "유지보수·운영", "ISP·컨설팅")])


class WizardInfoForm(forms.Form):
    PICKED = ("period", "budget", "contract_method")   # 후보를 고를 수 있는 칸
    title = forms.CharField(label="사업명", max_length=300)
    org = forms.CharField(label="발주기관", max_length=100, required=False)
    period = forms.CharField(label="사업기간", max_length=100, required=False,
                             widget=forms.TextInput(attrs={"placeholder": "계약일로부터 8개월"}))
    budget = forms.CharField(label="사업예산", max_length=100, required=False,
                             widget=forms.TextInput(attrs={"placeholder": "금 일십억원정(₩1,000,000,000, 부가세 포함)"}))
    manager_dept = forms.CharField(label="담당 부서", max_length=100, required=False)
    manager_name = forms.CharField(label="담당자", max_length=50, required=False)
    manager_contact = forms.CharField(label="연락처", max_length=100, required=False)
    contract_method = forms.CharField(label="계약방식", max_length=100, required=False,
                                      widget=forms.TextInput(attrs={"placeholder": "협상에 의한 계약"}))
    background = forms.CharField(label="추진 배경 및 필요성", required=False, max_length=3000,
                                 widget=forms.Textarea(attrs={**_AREA, "placeholder": "현행 ERP 가 노후화되어 유지보수 비용이 늘고, 모바일 결재가 안 됨"}))
    goal = forms.CharField(label="사업 목표", required=False, max_length=3000,
                           widget=forms.Textarea(attrs={**_AREA, "placeholder": "회계·인사 업무 통합\n모바일에서 결재·조회"}))
    scope = forms.CharField(label="사업 범위", required=False, max_length=3000,
                            widget=forms.Textarea(attrs={**_AREA, "placeholder": "재무회계, 인사급여 시스템 고도화\n기존 데이터 이관\n사용자 교육"}))
    schedule = forms.CharField(label="추진 일정", required=False, max_length=2000,
                               widget=forms.Textarea(attrs={"rows": 2}), help_text="비워 두면 '작성 필요'로 표시합니다")
    effect = forms.CharField(label="기대 효과", required=False, max_length=2000,
                             widget=forms.Textarea(attrs={"rows": 2}), help_text="비워 두면 '작성 필요'로 표시합니다")
    # 사업기간·사업예산·계약방식에서 고른 후보 (infopick). 빈 값·'직접입력'이면 칸에 적은 그대로.
    # 3단계 화면에선 라디오로 그리고, 다른 단계에선 숨은 칸으로 들고 다님
    period_pick = forms.CharField(required=False, max_length=100, widget=forms.HiddenInput)
    budget_pick = forms.CharField(required=False, max_length=100, widget=forms.HiddenInput)
    contract_method_pick = forms.CharField(required=False, max_length=100, widget=forms.HiddenInput)
    style_ref = StyleChoiceField(help_text="이 제안요청서의 말투·고유번호·글머리를 따라 씁니다")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial.setdefault("style_ref", settings.STYLE_REF)
        if settings.OUR_ORG:
            self.initial.setdefault("org", settings.OUR_ORG)

    def clean(self):
        data = super().clean()
        for name in self.PICKED:
            pick = (data.get(f"{name}_pick") or "").strip()
            if pick and pick != infopick.CUSTOM:
                data[name] = pick   # 후보를 고르면 그 값 (스크립트가 꺼져 칸이 비어 있어도)
        return data


class WizardTemplateForm(forms.Form):
    SOURCES = [("standard", "표준 양식"), ("upload", "쓰던 제안요청서 올리기"), ("db", "등록된 제안요청서에서 고르기")]
    source = forms.ChoiceField(label="양식", choices=SOURCES, widget=forms.RadioSelect, initial="standard")
    file = forms.FileField(label="제안요청서 파일 (HWP·HWPX·PDF)", required=False)
    doc = forms.IntegerField(required=False, widget=forms.HiddenInput)
    q = forms.CharField(label="찾기", required=False, max_length=100,
                        widget=forms.TextInput(attrs={"placeholder": "사업명이나 기관명"}))

    def clean(self):
        c = super().clean()
        c["document"] = None
        if c.get("source") in ("upload", "db"):
            d = (Document.objects.select_related("notice").filter(pk=c.get("doc")).first()
                 if c.get("doc") else None)
            if d is None:
                raise forms.ValidationError("파일을 올리거나 목록에서 제안요청서를 골라 주세요."
                                            if c.get("source") == "upload" else "목록에서 제안요청서를 골라 주세요.")
            c["document"] = d
        return c


class FreeMultipleField(forms.MultipleChoiceField):
    """보기를 정해 두지 않는 여러 값 (마법사 연계 대상 등: 후보가 데이터에 따라 바뀜). 값마다 길이만 봄"""

    def valid_value(self, value):
        return 0 < len(str(value)) <= 60


class WizardCriteriaForm(forms.Form):
    cats = forms.MultipleChoiceField(label="넣을 요구사항 분류", required=False, widget=forms.CheckboxSelectMultiple)
    keywords = forms.CharField(label="꼭 넣을 기능", required=False, max_length=300,
                               help_text="쉼표로 구분, 최대 5개. 목록에 없으면 새 요구사항으로 만듭니다",
                               widget=forms.TextInput(attrs={"placeholder": "전자결재 연계, 모바일 조회"}))

    def __init__(self, *args, **kwargs):
        from .wizard import CRITERIA
        super().__init__(*args, **kwargs)
        self.fields["cats"].choices = [(c, f"{name} ({c})") for c, name, _ in CRITERIA]
        # 고르기 칸 (reqparams): 4단계에선 라디오·입력 칸으로 따로 그리고, 다른 단계에선 숨은 칸으로 들고 다님
        add_param_fields(self)

    def params(self, cats) -> dict:
        """고른 분류(성능·보안)의 칸 중 정한 것만 {키: 값}"""
        from . import reqparams
        got = reqparams.picked(self.cleaned_data if self.is_bound and self.is_valid() else {})
        return {k: v for k, v in got.items() if reqparams.BY_KEY[k].category in cats}


class DraftItemForm(forms.ModelForm):
    class Meta:
        model = DraftItem
        fields = ["category", "name", "definition", "problem", "users", "actions", "integrations",
                  "constraints", "detail", "confirmed", "output"]
        widgets = {
            "problem": forms.Textarea(attrs={"rows": 2}),
            "actions": forms.Textarea(attrs={"rows": 5, "placeholder": "결재가 올라오면 모바일로 알림이 가게 해 주세요\n첨부파일 미리보기 가능 (20MB 이하)\n승인·반려 처리"}),
            "constraints": forms.Textarea(attrs={"rows": 2, "placeholder": "iOS·Android 지원"}),
            "integrations": forms.TextInput(attrs={"placeholder": "그룹웨어 전자결재, SSO"}),
            "detail": forms.Textarea(attrs={"rows": 6}),
        }
        labels = {"detail": "세부내용 (최종, 비워 두면 자동으로 채움)",
                  "confirmed": "세부내용을 읽고 확인했습니다 (확인 전이면 내려받은 파일에 노란색으로 표시)"}
        help_texts = {"actions": "한 줄에 하나씩. 짧은 구절('OCR 지원')이나 평소 말투('엑셀로 내려받을 수 있게 해 주세요') 모두 됩니다"}

    category = forms.ChoiceField(label="분류", choices=ReqCategory.choices)


class DepartmentMixin:
    """이름(User.first_name)과 따로 부서를 받는다 (선택). 부서는 Profile 에 저장한다"""

    def add_department(self, order: list[str]):
        initial = getattr(getattr(self.instance, "profile", None), "department", "") if self.instance.pk else ""
        self.fields["department"] = forms.CharField(label="부서", required=False, max_length=100, initial=initial,
                                                    help_text="선택 사항입니다")
        self.fields["first_name"].required = True
        self.order_fields(order)

    def save_department(self, user):
        Profile.objects.update_or_create(user=user, defaults={"department": (self.cleaned_data.get("department") or "").strip()})


class SignupForm(DepartmentMixin, UserCreationForm):
    """가입 신청: 관리자가 승인(활성)해야 로그인할 수 있음. 사번·이름은 필수, 부서는 선택"""
    class Meta(UserCreationForm.Meta):
        fields = ("username", "first_name")
        labels = {"username": "사번", "first_name": "이름"}
        help_texts = {"username": "숫자 6자리 사번을 입력해 주세요. 로그인할 때 이 사번을 씁니다",
                      "first_name": "관리자가 가입을 승인할 때 확인합니다"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        employee_number_field(self.fields["username"])
        self.add_department(["username", "first_name", "department", "password1", "password2"])


class ProfileForm(DepartmentMixin, forms.ModelForm):
    """마이페이지: 내 이름·부서·이메일 (사번·권한은 여기서 바꾸지 않음)"""
    class Meta:
        model = User
        fields = ("first_name", "email")
        labels = {"first_name": "이름", "email": "이메일"}
        help_texts = {"first_name": "관리자와 함께 사용하는 사람이 나를 알아볼 수 있게 적어 주세요", "email": "선택 사항입니다"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.add_department(["first_name", "department", "email"])

    def save(self, commit=True):
        user = super().save(commit)
        if commit:
            self.save_department(user)
        return user


class MemberEditForm(DepartmentMixin, forms.ModelForm):
    """관리자가 고치는 회원 정보: 사번(로그인 이름)·이름·부서·이메일. 사번은 중복·형식을 검사한다"""
    class Meta:
        model = User
        fields = ("username", "first_name", "email")
        labels = {"username": "사번", "first_name": "이름", "email": "이메일"}
        help_texts = {"username": "숫자 6자리. 로그인할 때 쓰는 사번이고, 변경하면 그 사람은 새 사번으로 로그인해야 합니다",
                      "email": "선택 사항입니다"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 6자리 규칙 이전에 만든 계정(예: 시험용 계정)은 사번을 그대로 두면 다른 칸을 고칠 수 있게 규칙을 적용하지 않는다
        self.legacy = bool(self.instance.pk) and not EMP_NO_RULE.regex.match(self.instance.username)
        if not self.legacy:
            employee_number_field(self.fields["username"])
        self.add_department(["username", "first_name", "department", "email"])

    def clean_username(self):
        value = self.cleaned_data["username"]
        if self.legacy and value != self.instance.username:  # 바꾼다면 새 사번은 6자리여야 함
            EMP_NO_RULE(value)
        return value

    def save(self, commit=True):
        user = super().save(commit)
        if commit:
            self.save_department(user)
        return user


class ProjectEditForm(forms.ModelForm):
    """사업 정보 수정. 묶음 키(key)는 재공고·변경공고를 묶는 데 쓰이므로 고치지 않는다"""
    fields_text = forms.CharField(label="분야 목록", required=False,
                                  help_text="쉼표로 구분, 점수 높은 순. 분류 규칙을 다시 돌리면(classify_projects) 덮어쓸 수 있습니다")

    class Meta:
        model = Project
        fields = ["name", "org", "demand_org", "amount", "first_seen", "field", "biz_type", "org_type", "note"]
        widgets = {"first_seen": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), "note": forms.Textarea(attrs={"rows": 3})}
        help_texts = {"field": "주 분야 하나. 분류 규칙을 다시 돌리면 덮어쓸 수 있습니다"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fields_text"].initial = ", ".join(self.instance.fields or [])

    def clean(self):
        data = super().clean()
        names = [x.strip() for x in (data.get("fields_text") or "").replace("，", ",").split(",") if x.strip()]
        main = (data.get("field") or "").strip()
        if main and main not in names:
            names.insert(0, main)
        data["fields_list"] = list(dict.fromkeys(names))
        return data

    def save(self, commit=True):
        from .store import REFRESHED_FIELDS
        obj = super().save(commit=False)
        obj.fields = self.cleaned_data["fields_list"]
        # 공고를 다시 받을 때 갱신하는 칸 중 여기서 바꾼 칸은 앞으로 덮어쓰지 않게 기록
        edited = set(self.changed_data) & set(REFRESHED_FIELDS)
        obj.manual_fields = sorted(set(obj.manual_fields or []) | edited)
        if commit:
            obj.save()
        return obj


class RequirementEditForm(forms.ModelForm):
    class Meta:
        model = Requirement
        fields = ["req_id", "category", "name", "definition", "detail", "output"]
        widgets = {"definition": forms.Textarea(attrs={"rows": 3}), "detail": forms.Textarea(attrs={"rows": 10}),
                   "output": forms.Textarea(attrs={"rows": 2})}
        help_texts = {"detail": "항목마다 한 줄. '· '로 시작하면 세부항목 수에 셉니다"}

    def save(self, commit=True):
        obj = super().save(commit=False)
        lines = [l for l in (obj.detail or "").splitlines() if l.strip()]
        bullets = [l for l in lines if l.lstrip().startswith("·")]
        obj.detail_count = len(bullets) or len(lines)
        obj.edited = True   # 다시 파싱해도 이 문서의 요구사항을 지우지 않게
        if commit:
            obj.save()
        from . import gaps
        gaps.bump_version()   # 명칭·분류가 바뀌면 누락 점검 묶음을 다시 만들게
        return obj
