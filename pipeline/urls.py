from django.urls import path

from . import views

app_name = "pipeline"

urlpatterns = [
    path("", views.home, name="home"),
    path("search/", views.search, name="search"),
    path("search/suggest/", views.search_suggest, name="search_suggest"),
    path("projects/", views.project_list, name="project_list"),
    path("projects/<int:pk>/", views.project_detail, name="project_detail"),
    path("documents/<int:pk>/", views.document_text, name="document_text"),
    path("upload/", views.upload, name="upload"),
    path("me/", views.mypage, name="mypage"),
    path("me/password/", views.MyPasswordChangeView.as_view(), name="mypage_password"),
    path("drafts/", views.draft_list, name="draft_list"),
    path("drafts/new/", views.draft_edit, name="draft_new"),
    path("drafts/<int:pk>/", views.draft_detail, name="draft_detail"),
    path("drafts/<int:pk>/gaps/", views.draft_gaps, name="draft_gaps"),
    path("drafts/<int:pk>/edit/", views.draft_edit, name="draft_edit"),
    path("drafts/<int:pk>/items/new/", views.item_edit, name="item_new"),
    path("drafts/<int:pk>/autofill/", views.autofill, name="autofill"),
    path("drafts/<int:pk>/items/<int:item_pk>/", views.item_edit, name="item_edit"),
    path("drafts/<int:pk>/items/<int:item_pk>/delete/", views.item_delete, name="item_delete"),
    path("drafts/<int:pk>/export.xlsx", views.draft_export, name="draft_export"),
    path("drafts/<int:pk>/live/", views.draft_live, name="draft_live"),
    path("drafts/<int:pk>/share/", views.draft_share, name="draft_share"),
]
