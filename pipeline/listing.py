"""목록 화면 공통: 정렬(?sort=키 / -키), 페이지 크기(?per=), 페이지 나누기(?page=)"""
from django.core.paginator import Paginator
from django.db.models import F

PER_PAGE_CHOICES = (20, 50, 100)


def per_page(request, default: int) -> int:
    try:
        n = int(request.GET.get("per", ""))
    except ValueError:
        return default
    return n if n in PER_PAGE_CHOICES else default


def sort_order(request, sorts: dict, default: str) -> tuple[str, list]:
    """sorts: 키 → DB 필드. 반환: (적용한 정렬 값 '키' 또는 '-키', order_by 목록). 빈 값은 항상 뒤로"""
    s = request.GET.get("sort") or default
    key = s.lstrip("-")
    if key not in sorts:
        s, key = default, default.lstrip("-")
    desc = s.startswith("-")
    field = F(sorts[key])
    first = field.desc(nulls_last=True) if desc else field.asc(nulls_last=True)
    return s, [first, "-pk"]


def paginate(request, qs, per: int):
    page = Paginator(qs, per).get_page(request.GET.get("page"))
    page.elided = list(page.paginator.get_elided_page_range(page.number, on_each_side=2, on_ends=1))
    page.ellipsis = page.paginator.ELLIPSIS
    page.per = per
    page.per_choices = PER_PAGE_CHOICES
    return page
