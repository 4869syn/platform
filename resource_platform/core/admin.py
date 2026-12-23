from django.contrib import admin
from .models import Banner, KnowledgeDoc, Script, Note, Tool, Announcement, Skill, ScheduledTask, TaskRun


@admin.register(Banner)
class BannerAdmin(admin.ModelAdmin):
    list_display = ['title', 'sort_order', 'is_active', 'created_at']
    list_editable = ['sort_order', 'is_active']
    list_filter = ['is_active']


@admin.register(KnowledgeDoc)
class KnowledgeDocAdmin(admin.ModelAdmin):
    list_display = ['title', 'doc_type', 'category', 'views', 'is_shared', 'uploaded_at']
    list_editable = ['is_shared']
    list_filter = ['doc_type', 'category', 'is_shared']
    search_fields = ['title', 'summary']


@admin.register(Script)
class ScriptAdmin(admin.ModelAdmin):
    list_display = ['name', 'version', 'downloads', 'is_shared', 'updated_at']
    list_editable = ['is_shared']
    search_fields = ['name', 'scene']


@admin.register(Note)
class NoteAdmin(admin.ModelAdmin):
    list_display = ['title', 'tag', 'author', 'is_shared', 'published_at']
    list_editable = ['is_shared']
    list_filter = ['tag', 'is_shared']
    search_fields = ['title', 'content']


@admin.register(Tool)
class ToolAdmin(admin.ModelAdmin):
    list_display = ['name', 'category', 'is_hot', 'is_new', 'created_at']
    list_editable = ['is_hot', 'is_new']
    list_filter = ['category', 'is_hot', 'is_new']


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ['title', 'ann_type', 'created_at']
    list_filter = ['ann_type']


@admin.register(Skill)
class SkillAdmin(admin.ModelAdmin):
    list_display = ['icon', 'name', 'source', 'prompt_type', 'sort_order', 'is_active', 'updated_at']
    list_editable = ['sort_order', 'is_active']
    list_filter = ['source', 'prompt_type', 'is_active']
    search_fields = ['name', 'description']


@admin.register(ScheduledTask)
class ScheduledTaskAdmin(admin.ModelAdmin):
    list_display = ['name', 'schedule_type', 'interval_minutes', 'daily_time', 'is_active', 'last_run', 'next_run']
    list_editable = ['is_active']
    list_filter = ['schedule_type', 'is_active']
    search_fields = ['name', 'prompt']
    readonly_fields = ['last_run', 'next_run']

    def save_model(self, request, obj, form, change):
        # 保存时重算下次执行时间（新建、调度字段变更或重新启用时）
        if not change or obj.next_run is None or form.cleaned_data.get('is_active'):
            obj.next_run = obj.compute_next_run()
        super().save_model(request, obj, form, change)


@admin.register(TaskRun)
class TaskRunAdmin(admin.ModelAdmin):
    list_display = ['task', 'status', 'created_at']
    list_filter = ['status']
    readonly_fields = ['task', 'status', 'output', 'error_message', 'created_at']

    def has_add_permission(self, request):
        return False
