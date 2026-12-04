"""
관리자 화면 (http://127.0.0.1:8000/admin/)

사업·공고·요구사항 조회와 기능 태그 검수 화면으로 사용합니다.
"""
from django.contrib import admin
from django.db.models import Count

from .models import Document, Notice, Project, Requirement, Run, Tag

admin.site.site_header = "정보화사업 동향 관리"
admin.site.site_title = "정보화사업 동향"
admin.site.index_title = "데이터 관리"


class NoticeInline(admin.TabularInline):
    model = Notice
    fields = ("source", "notice_no", "notice_ord", "title", "posted", "amount", "status")
    readonly_fields = fields
    extra = 0
    can_delete = False
    show_change_link = True


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("name", "demand_org", "first_seen", "amount", "field", "biz_type", "notice_count", "req_count")
    list_filter = ("field", "biz_type", "org_type")
    search_fields = ("name", "org", "demand_org", "key")
    date_hierarchy = "first_seen"
    inlines = [NoticeInline]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            _notices=Count("notices", distinct=True), _reqs=Count("requirements", distinct=True))

    @admin.display(description="공고 수", ordering="_notices")
    def notice_count(self, obj):
        return obj._notices

    @admin.display(description="요구사항 수", ordering="_reqs")
    def req_count(self, obj):
        return obj._reqs


class DocumentInline(admin.TabularInline):
    model = Document
    fields = ("file_name", "kind", "parsed", "duplicate_of", "size")
    readonly_fields = ("file_name", "size", "duplicate_of")
    extra = 0
    show_change_link = True


@admin.register(Notice)
class NoticeAdmin(admin.ModelAdmin):
    list_display = ("title", "source", "notice_no", "notice_ord", "demand_org", "posted", "amount", "status", "project")
    list_filter = ("source", "status", "contract_method")
    search_fields = ("title", "notice_no", "prespec_no", "org", "demand_org")
    list_select_related = ("project",)
    date_hierarchy = "posted"
    raw_id_fields = ("project",)
    readonly_fields = ("first_collected", "last_collected")
    inlines = [DocumentInline]


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ("file_name", "kind", "notice", "parsed", "duplicate_of", "size")
    list_filter = ("kind", "parsed")
    list_select_related = ("notice", "duplicate_of")
    search_fields = ("file_name", "notice__title")
    raw_id_fields = ("notice", "duplicate_of")


class TagInline(admin.TabularInline):
    model = Tag
    fields = ("name", "method", "rule_version", "confidence", "reviewed")
    extra = 0


@admin.register(Requirement)
class RequirementAdmin(admin.ModelAdmin):
    list_display = ("req_id", "name", "category", "project", "detail_count")
    list_filter = ("category", "document__notice__source")  # 사업은 수만 개라 필터 목록에 넣지 않음 (검색 사용)
    list_select_related = ("project",)
    search_fields = ("req_id", "name", "definition", "detail")
    raw_id_fields = ("document", "project")
    inlines = [TagInline]


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    """검수 화면: 검수 안 된 태그를 걸러서 바로 수정·체크"""
    list_display = ("requirement", "name", "method", "rule_version", "confidence", "reviewed")
    list_editable = ("name", "reviewed")
    list_filter = ("reviewed", "method", "rule_version", "name")
    search_fields = ("name", "requirement__name", "requirement__detail")
    raw_id_fields = ("requirement",)


@admin.register(Run)
class RunAdmin(admin.ModelAdmin):
    list_display = ("started", "kind", "source", "window_begin", "window_end", "status", "finished")
    list_filter = ("kind", "status", "source")
    readonly_fields = [f.name for f in Run._meta.fields]
