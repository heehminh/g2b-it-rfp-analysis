from django.urls import path

from . import report_views, staff, views

app_name = "pipeline"

urlpatterns = [
    path("", views.home, name="home"),
    path("tour/", views.tour, name="tour"),
    path("search/", views.search, name="search"),
    path("search/suggest/", views.search_suggest, name="search_suggest"),
    path("report/", report_views.report_view, name="report"),
    path("report/generate/", report_views.report_generate, name="report_generate"),
    path("projects/", views.project_list, name="project_list"),
    path("projects/<int:pk>/", views.project_detail, name="project_detail"),
    path("documents/<int:pk>/", views.document_text, name="document_text"),
    path("trends/", views.trends, name="trends"),
    path("upload/", views.upload, name="upload"),
    path("members/", views.members, name="members"),
    path("members/approvals/", views.member_approvals, name="member_approvals"),
    path("members/<int:pk>/", staff.member_detail, name="member_detail"),
    path("manage/tags/", staff.tags_review, name="tags_review"),
    path("manage/hot-terms/", staff.hot_terms_review, name="hot_terms_review"),
    path("manage/runs/", staff.runs, name="runs"),
    path("projects/<int:pk>/edit/", staff.project_edit, name="project_edit"),
    path("requirements/<int:pk>/edit/", staff.requirement_edit, name="requirement_edit"),
    path("requirements/<int:pk>/delete/", staff.requirement_delete, name="requirement_delete"),
    path("me/", views.mypage, name="mypage"),
    path("me/password/", views.MyPasswordChangeView.as_view(), name="mypage_password"),
    path("drafts/", views.draft_list, name="draft_list"),
    path("drafts/new/", views.draft_edit, name="draft_new"),
    path("drafts/<int:pk>/", views.draft_detail, name="draft_detail"),
    path("drafts/<int:pk>/gaps/", views.draft_gaps, name="draft_gaps"),
    path("drafts/<int:pk>/edit/", views.draft_edit, name="draft_edit"),
    path("drafts/<int:pk>/items/new/", views.item_edit, name="item_new"),
    path("drafts/<int:pk>/autofill/", views.autofill, name="autofill"),
    path("drafts/<int:pk>/ai-polish/", views.ai_polish, name="ai_polish"),
    path("drafts/<int:pk>/items/<int:item_pk>/", views.item_edit, name="item_edit"),
    path("drafts/<int:pk>/items/<int:item_pk>/delete/", views.item_delete, name="item_delete"),
    path("drafts/<int:pk>/export.xlsx", views.draft_export, name="draft_export"),
    path("drafts/<int:pk>/live/", views.draft_live, name="draft_live"),
    path("drafts/<int:pk>/share/", views.draft_share, name="draft_share"),
]
