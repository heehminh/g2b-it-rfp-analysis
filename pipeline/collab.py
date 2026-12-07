"""초안 같이 쓰기: 권한 확인, 지금 보고 있는 사람 표시, 변경 감지

- 권한: 작성자(owner) > 편집자(editor) > 보기 전용(viewer). 공유받지 않은 사람에게는 초안이 없는 것처럼(404) 보인다.
- 접속 표시는 DB가 아니라 캐시에 둔다. 자동 수집이 DB를 오래 붙잡는 동안에도 화면이 멈추지 않게 하려는 것이고,
  기본 캐시(프로세스 메모리)는 서버 프로세스가 하나일 때만 맞다. 여러 프로세스로 돌리면 공유 캐시를 설정해야 한다.
"""
import hashlib

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404

from .models import Draft, DraftMember, DraftRole

OWNER = "owner"
EDITOR = DraftRole.EDITOR.value
VIEWER = DraftRole.VIEWER.value
RANK = {VIEWER: 1, EDITOR: 2, OWNER: 3}
ROLE_LABELS = {OWNER: "작성자", EDITOR: "편집자", VIEWER: "보기 전용"}

PRESENCE_TTL = 20  # 초: 이 안에 화면이 신호를 보냈으면 '지금 보고 있는 사람'


def max_participants() -> int:
    return int(getattr(settings, "DRAFT_MAX_PARTICIPANTS", 4))


def role_of(draft: Draft, user) -> str | None:
    if draft.owner_id == user.pk:
        return OWNER
    return DraftMember.objects.filter(draft=draft, user=user).values_list("role", flat=True).first()


def access(user, pk, need: str = VIEWER) -> tuple[Draft, str]:
    """초안과 내 권한을 돌려준다. 공유받지 않았으면 404, 권한이 모자라면 403."""
    draft = Draft.objects.select_related("owner").filter(pk=pk).first()
    role = role_of(draft, user) if draft else None
    if role is None:
        raise Http404("초안이 없습니다.")
    if RANK[role] < RANK[need]:
        raise PermissionDenied("이 초안을 고칠 권한이 없습니다.")
    return draft, role


def visible_drafts(user):
    """내가 쓴 초안 + 공유받은 초안"""
    return Draft.objects.filter(Q(owner=user) | Q(members__user=user)).distinct()


def my_roles(user) -> dict[int, str]:
    """공유받은 초안 번호 → 내 권한"""
    return dict(DraftMember.objects.filter(user=user).values_list("draft_id", "role"))


def participants(draft: Draft) -> list[tuple[object, str]]:
    """[(사용자, 권한)] 작성자가 맨 앞"""
    out = [(draft.owner, OWNER)]
    out += [(m.user, m.role) for m in draft.members.select_related("user")]
    return out


def seats_left(draft: Draft) -> int:
    return max_participants() - 1 - draft.members.count()


def find_candidate(username: str):
    """공유할 수 있는 사용자 (승인된 계정만)"""
    return get_user_model().objects.filter(username=username.strip(), is_active=True).first()


# ---------------------------------------------------------------- 변경 감지

def signature(draft: Draft) -> str:
    """항목 목록·각 항목의 수정 번호·초안 정보가 바뀌면 달라지는 짧은 값"""
    d = Draft.objects.only("title", "system", "updated").get(pk=draft.pk)
    rows = list(draft.items.order_by("pk").values_list("pk", "rev"))
    raw = repr((rows, d.title, d.system, d.updated.isoformat()))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------- 지금 보고 있는 사람

def _key(draft_pk: int, user_pk: int) -> str:
    return f"draft-live:{draft_pk}:{user_pk}"


def beat(draft: Draft, user, item_pk: int | None) -> None:
    cache.set(_key(draft.pk, user.pk), {"name": user.get_username(), "item": item_pk}, PRESENCE_TTL)


def others(draft: Draft, user) -> list[dict]:
    ids = [u.pk for u, _ in participants(draft) if u.pk != user.pk]
    got = cache.get_many([_key(draft.pk, i) for i in ids])
    return sorted(got.values(), key=lambda v: v["name"])
