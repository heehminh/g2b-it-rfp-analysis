from pathlib import Path

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.conf import settings

from .models import Draft, DraftItem, ReqCategory, Source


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


class DraftForm(forms.ModelForm):
    class Meta:
        model = Draft
        fields = ["title", "system", "memo"]
        widgets = {"memo": forms.Textarea(attrs={"rows": 3})}


class DraftItemForm(forms.ModelForm):
    class Meta:
        model = DraftItem
        fields = ["category", "name", "definition", "problem", "users", "actions", "integrations",
                  "constraints", "detail", "output"]
        widgets = {
            "problem": forms.Textarea(attrs={"rows": 2}),
            "actions": forms.Textarea(attrs={"rows": 5, "placeholder": "결재 요청 푸시 알림\n첨부파일 미리보기 가능 (20MB 이하)\n승인·반려 처리"}),
            "constraints": forms.Textarea(attrs={"rows": 2, "placeholder": "iOS·Android 지원"}),
            "integrations": forms.TextInput(attrs={"placeholder": "그룹웨어 전자결재, SSO"}),
            "detail": forms.Textarea(attrs={"rows": 6}),
        }
        labels = {"detail": "세부내용 (최종, 비워 두면 자동 변환 문장 사용)"}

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
