from pathlib import Path

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.conf import settings

from . import style
from .models import Draft, DraftItem, ReqCategory, Source

User = get_user_model()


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


class DraftForm(forms.ModelForm):
    style_ref = StyleChoiceField(help_text="이 제안요청서의 말투·고유번호·글머리를 따라 씁니다")

    class Meta:
        model = Draft
        fields = ["title", "system", "style_ref", "memo"]
        widgets = {"memo": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.initial.setdefault("style_ref", settings.STYLE_REF)


class DraftItemForm(forms.ModelForm):
    class Meta:
        model = DraftItem
        fields = ["category", "name", "definition", "problem", "users", "actions", "integrations",
                  "constraints", "detail", "output"]
        widgets = {
            "problem": forms.Textarea(attrs={"rows": 2}),
            "actions": forms.Textarea(attrs={"rows": 5, "placeholder": "결재 올리면 폰으로 알림 가게 해줘\n첨부파일 미리보기 가능 (20MB 이하)\n승인·반려 처리"}),
            "constraints": forms.Textarea(attrs={"rows": 2, "placeholder": "iOS·Android 지원"}),
            "integrations": forms.TextInput(attrs={"placeholder": "그룹웨어 전자결재, SSO"}),
            "detail": forms.Textarea(attrs={"rows": 6}),
        }
        labels = {"detail": "세부내용 (최종, 비워 두면 자동으로 채움)"}
        help_texts = {"actions": "한 줄에 하나씩. 짧은 구절('OCR 지원')이나 평소 말투('엑셀로 뽑을 수 있게 해줘') 모두 됩니다"}

    category = forms.ChoiceField(label="분류", choices=ReqCategory.choices)


class SignupForm(UserCreationForm):
    """가입 신청: 관리자가 승인(활성)해야 로그인할 수 있음"""
    class Meta(UserCreationForm.Meta):
        fields = ("username", "first_name")
        labels = {"first_name": "이름·부서"}
        help_texts = {"first_name": "관리자가 가입을 승인할 때 확인합니다"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True


class ProfileForm(forms.ModelForm):
    """마이페이지: 내 이름·부서와 이메일 (아이디·권한은 여기서 바꾸지 않음)"""
    class Meta:
        model = User
        fields = ("first_name", "email")
        labels = {"first_name": "이름·부서", "email": "이메일"}
        help_texts = {"first_name": "관리자와 같이 쓰는 사람이 나를 알아볼 수 있게 적어 주세요", "email": "선택 사항입니다"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
