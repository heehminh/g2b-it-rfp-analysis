from django.contrib import admin
from django.urls import include, path

from pipeline.views import signup

urlpatterns = [
    path("", include("pipeline.urls")),
    path("accounts/signup/", signup, name="signup"),
    path("accounts/", include("django.contrib.auth.urls")),
    path("admin/", admin.site.urls),
]
