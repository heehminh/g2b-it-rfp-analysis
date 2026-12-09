from django.contrib.auth import views as auth_views
from django.urls import include, path

from pipeline.auth import ThrottledLoginView
from pipeline.views import signup

# Django 관리자 화면(/admin/)과 비밀번호 재설정 화면은 쓰지 않는다.
# 로그인·로그아웃만 두고, 회원·데이터 관리는 pipeline 앱의 관리 화면(/members/, /manage/ …)에서 한다.
urlpatterns = [
    path("", include("pipeline.urls")),
    path("accounts/signup/", signup, name="signup"),
    path("accounts/login/", ThrottledLoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
]
