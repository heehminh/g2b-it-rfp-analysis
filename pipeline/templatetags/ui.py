"""화면 공통 도우미: 정적 파일 주소에 수정 시각을 붙여 브라우저 캐시를 넘기고, 최근 공고 표시(NEW)"""
from datetime import date, datetime, timedelta

from django import template
from django.utils.safestring import mark_safe
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@register.simple_tag
def asset(path: str) -> str:
    """{% asset 'pipeline/app.css' %} → /static/pipeline/app.css?v=<수정 시각>"""
    url = static(path)
    found = finders.find(path)
    if isinstance(found, str):
        try:
            import os
            return f"{url}?v={int(os.path.getmtime(found))}"
        except OSError:
            pass
    return url


@register.filter
def is_new(value, days=7) -> bool:
    """날짜가 최근 days(기본 7)일 안이면 True"""
    if not value:
        return False
    if isinstance(value, datetime):
        value = value.date()
    return isinstance(value, date) and date.today() - value <= timedelta(days=int(days))


@register.filter
def nobullet(text) -> str:
    """{{ 글|nobullet }} → 원문 글머리표('ㅇ', '○') 정리 (예전에 저장한 리포트 예시 글)"""
    from ..report import clean_bullets
    return clean_bullets(str(text or ""))


@register.filter
def won(x) -> str:
    """{{ 금액|won }} → '3.2억', '4,500만'"""
    from ..report import won as _won
    return _won(x)


@register.filter
def get_item(d, key):
    """{{ 사전|get_item:키 }}"""
    try:
        return d.get(key, key)
    except AttributeError:
        return key


@register.simple_tag
def field_widget(field, describedby: str = "", has_help=False, invalid=False):
    """폼 필드를 그리되 도움말·오류 문구를 aria-describedby 로 연결하고, 오류가 있으면 aria-invalid 를 붙인다.
    {% field_widget f %}  /  {% field_widget f "login-error" %} (추가로 연결할 id). 템플릿이 따로 넘긴 도움말이 있으면 세 번째 인자에 넘긴다. 폼 전체 오류(로그인 실패 등)면 invalid=form.errors"""
    ids = []
    if field.help_text or has_help:
        ids.append(f"{field.auto_id}_help")
    if field.errors:
        ids.append(f"{field.auto_id}_err")
    if describedby:
        ids.append(describedby)
    attrs = {}
    if ids:
        attrs["aria-describedby"] = " ".join(ids)
    if field.errors or invalid:
        attrs["aria-invalid"] = "true"
    return mark_safe(field.as_widget(attrs=attrs))


@register.simple_tag
def pending_signups() -> int:
    """승인 대기 중인 가입 신청 수 (관리자 메뉴의 알림 표시용)"""
    from django.contrib.auth import get_user_model

    from ..views import PENDING
    return get_user_model().objects.filter(PENDING).count()


@register.filter
def who(user) -> str:
    """{{ 사용자|who }} → '부서 이름(사번)' (부서·이름이 없으면 생략, 모두 없으면 사번)"""
    from .. import collab
    return collab.label(user)


@register.simple_tag
def term_url(name: str, month: str = "") -> str:
    """업계 동향 용어 화면 주소: /trends/term?word=용어[&month=YYYY-MM] (번호 대신 용어 이름이 보이게)"""
    from urllib.parse import urlencode
    from django.urls import reverse
    q = {"word": name, **({"month": month} if month else {})}
    return reverse("pipeline:term_detail") + "?" + urlencode(q)
