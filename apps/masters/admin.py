from django.contrib import admin
from django.contrib.admin import RelatedOnlyFieldListFilter

from .models import Master, WorkSchedule, ScheduleException
from .utils import MasterAdminMixin, ScheduleAdminMixin, WorkScheduleInlineAdminMixin, ScheduleExceptionAdminMixin


class WorkScheduleInline(WorkScheduleInlineAdminMixin, admin.TabularInline):
    model = WorkSchedule
    extra = 0
    max_num = 7
    fields = ('day_of_week', 'start_time', 'end_time', 'is_working')


@admin.register(Master)
class MasterAdmin(MasterAdminMixin, admin.ModelAdmin):
    fields = ('user', 'is_active', 'exceptions_link', 'services', 'bio', 'photo')
    list_per_page = 15
    list_display = ('master_name', 'master_email', 'master_phone', 'is_active', 'user_is_active')
    list_filter = ('is_active', 'user__is_active')
    search_fields = ('user__email', 'user__first_name', 'user__phone')
    raw_id_fields = ('user',)
    filter_horizontal = ('services',)
    inlines = (WorkScheduleInline,)


@admin.register(WorkSchedule)
class WorkScheduleAdmin(ScheduleAdminMixin, admin.ModelAdmin):
    fields = ('master', 'day_of_week', 'start_time', 'end_time', 'is_working')
    list_display = ('master', 'day_of_week', 'start_time', 'end_time', 'is_working')
    list_filter = ('master__is_active', 'day_of_week', 'is_working', ('master', RelatedOnlyFieldListFilter))
    list_per_page = 15
    list_select_related = ('master__user',)
    search_fields = ('master__user__first_name', 'master__user__phone', 'master__user__email')
    readonly_fields = ('master', 'day_of_week')



@admin.register(ScheduleException)
class ScheduleExceptionAdmin(ScheduleAdminMixin, ScheduleExceptionAdminMixin, admin.ModelAdmin):
    fields = ('master', 'date', 'is_working', 'start_time', 'end_time', 'reason')
    list_display = ('master', 'date', 'is_working', 'start_time', 'end_time', 'reason')
    list_filter = ('master__is_active', 'is_working', 'date', ('master', RelatedOnlyFieldListFilter))
    list_per_page = 15
    list_select_related = ('master__user',)
    search_fields = ('reason', 'master__user__first_name', 'master__user__phone', 'master__user__email')
    readonly_fields = ('master', 'date', 'is_working', 'start_time', 'end_time',)
