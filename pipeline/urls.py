from django.urls import path

from . import ask_views, report_views, staff, views

app_name = "pipeline"

urlpatterns = [
    path("", views.home, name="home"),
    path("tour/", views.tour, name="tour"),
    path("search/", views.search, name="search"),
    path("search/suggest/", views.search_suggest, name="search_suggest"),
    path("report/", report_views.report_view, name="report"),
    path("report/generate/", report_views.report_generate, name="report_generate"),
    path("report/sector", report_views.report_sector, name="report_sector"),
    path("report/policy/ignore", report_views.policy_ignore, name="policy_ignore"),     # 관리자: 제도·지침 잡음 묶음 제외
    path("report/policy/restore", report_views.policy_restore, name="policy_restore"),       # ?month=YYYY-MM&name=분야[&biz=사업유형]
    path("projects/", views.project_list, name="project_list"),
    path("projects/<int:pk>/", views.project_detail, name="project_detail"),
    path("documents/<int:pk>/", views.document_text, name="document_text"),
    path("trends/", views.trends, name="trends"),
    path("ask/", ask_views.ask_page, name="ask"),
    path("ask/run/", ask_views.ask_run, name="ask_run"),
    path("trends/term", report_views.term_detail, name="term_detail"),               # ?word=용어&month=YYYY-MM
    path("trends/term/", report_views.term_detail_old),                              # 예전 주소(?term=, 번호) → 새 주소로
    path("trends/term/<int:pk>/", report_views.term_detail_old),
    path("trends/term/remove", report_views.term_remove, name="term_remove"),
    path("upload/", views.upload, name="upload"),
    path("members/", views.members, name="members"),
    path("members/approvals/", views.member_approvals, name="member_approvals"),
    path("members/<int:pk>/", staff.member_detail, name="member_detail"),
    path("manage/tags/", staff.tags_review, name="tags_review"),
    path("manage/hot-terms/", staff.hot_terms_review, name="hot_terms_review"),
    path("manage/runs/", staff.runs, name="runs"),
    path("manage/std-reqs/", staff.std_reqs, name="std_reqs"),
    path("manage/std-reqs/<int:pk>/", staff.std_req_edit, name="std_req_edit"),
    path("projects/<int:pk>/edit/", staff.project_edit, name="project_edit"),
    path("requirements/<int:pk>/edit/", staff.requirement_edit, name="requirement_edit"),
    path("requirements/<int:pk>/delete/", staff.requirement_delete, name="requirement_delete"),
    path("me/", views.mypage, name="mypage"),
    path("me/password/", views.MyPasswordChangeView.as_view(), name="mypage_password"),
    path("drafts/", views.draft_list, name="draft_list"),
    path("drafts/new/", views.draft_edit, name="draft_new"),
    path("drafts/wizard/", views.draft_wizard, name="draft_wizard"),
    path("drafts/<int:pk>/", views.draft_detail, name="draft_detail"),
    path("drafts/<int:pk>/gaps/", views.draft_gaps, name="draft_gaps"),
    path("drafts/<int:pk>/names/", views.draft_names, name="draft_names"),
    path("drafts/<int:pk>/edit/", views.draft_edit, name="draft_edit"),
    path("drafts/<int:pk>/items/new/", views.item_edit, name="item_new"),
    path("drafts/<int:pk>/autofill/", views.autofill, name="autofill"),
    path("drafts/<int:pk>/ai-polish/", views.ai_polish, name="ai_polish"),
    path("drafts/<int:pk>/items/<int:item_pk>/", views.item_edit, name="item_edit"),
    path("drafts/<int:pk>/items/<int:item_pk>/delete/", views.item_delete, name="item_delete"),
    path("drafts/<int:pk>/items/<int:item_pk>/confirm/", views.item_confirm, name="item_confirm"),
    path("drafts/<int:pk>/export.xlsx", views.draft_export, name="draft_export"),
    path("drafts/<int:pk>/export.docx", views.draft_export_docx, name="draft_export_docx"),
    path("drafts/<int:pk>/rfp.docx", views.draft_export_rfp, name="draft_export_rfp"),
    path("drafts/<int:pk>/rfp.pdf", views.draft_export_rfp, {"fmt": "pdf"}, name="draft_export_rfp_pdf"),
    path("drafts/<int:pk>/export.pdf", views.draft_export_docx, {"fmt": "pdf"}, name="draft_export_pdf"),
    path("drafts/<int:pk>/live/", views.draft_live, name="draft_live"),
    path("drafts/<int:pk>/share/", views.draft_share, name="draft_share"),
]
