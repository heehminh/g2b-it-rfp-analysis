"""목록 화면 링크: 검색 조건은 그대로 두고 page·sort·per 만 바꿈"""
from urllib.parse import urlencode

from django import template
from django.utils.html import format_html, format_html_join

register = template.Library()


def _params(context, **changes) -> dict:
    params = context["request"].GET.copy()
    for k, v in changes.items():
        if v is None or v == "":
            params.pop(k, None)
        else:
            params[k] = str(v)
    return params


@register.simple_tag(takes_context=True)
def qs(context, **changes) -> str:
    """현재 주소의 검색 조건에 changes 를 반영한 '?…' (값이 None 이면 그 조건을 뺌)"""
    params = _params(context, **changes)
    return "?" + params.urlencode() if params else "?"


@register.simple_tag(takes_context=True)
def hidden_params(context, *exclude) -> str:
    """현재 검색 조건을 hidden input 으로 (페이지 이동 폼용)"""
    params = context["request"].GET
    return format_html_join("", '<input type="hidden" name="{}" value="{}">',
                            ((k, v) for k in params for v in params.getlist(k) if k not in exclude))


@register.simple_tag(takes_context=True)
def sort_th(context, key: str, label: str, desc_first: bool = False, css: str = "") -> str:
    """정렬 가능한 표 머리글. 누르면 그 열로 정렬, 한 번 더 누르면 반대로. 페이지는 처음으로"""
    current = context.get("sort") or ""
    active = current.lstrip("-") == key
    if active:
        new = key if current.startswith("-") else "-" + key
        arrow = " ▼" if current.startswith("-") else " ▲"
    else:
        new = "-" + key if desc_first else key
        arrow = ""
    href = qs(context, sort=new, page=None)
    cls = ("sortable active " if active else "sortable ") + css
    aria = ("descending" if current.startswith("-") else "ascending") if active else "none"
    return format_html('<th class="{}" aria-sort="{}"><a href="{}">{}{}</a></th>', cls.strip(), aria, href, label, arrow)
