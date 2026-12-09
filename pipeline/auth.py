"""로그인 연속 실패 잠금.

같은 사번 + 같은 접속 주소에서 settings.LOGIN_MAX_FAILS 번 틀리면 LOGIN_LOCK_MINUTES 분 동안 로그인을 막는다.
(사번만으로 잠그면 남이 일부러 틀려서 내 계정을 막을 수 있으므로 접속 주소와 묶음.)
기록은 기본 캐시(서버 메모리)에 두므로 서버를 다시 켜면 비워진다.
"""
from django.conf import settings
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.http import HttpResponse


def _key(request) -> str:
    user = (request.POST.get("username") or "").strip().lower()[:150]
    return f"loginfail:{user}:{request.META.get('REMOTE_ADDR', '')}"


class ThrottledLoginView(LoginView):
    def post(self, request, *args, **kwargs):
        if cache.get(_key(request), 0) >= settings.LOGIN_MAX_FAILS:
            return HttpResponse(f"로그인에 여러 번 실패해 {settings.LOGIN_LOCK_MINUTES}분 동안 로그인할 수 없습니다. "
                                "잠시 뒤 다시 시도하세요.", status=429, content_type="text/plain; charset=utf-8")
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        key = _key(self.request)
        cache.set(key, cache.get(key, 0) + 1, settings.LOGIN_LOCK_MINUTES * 60)
        return super().form_invalid(form)

    def form_valid(self, form):
        cache.delete(_key(self.request))
        return super().form_valid(form)
