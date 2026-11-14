from django.apps import apps
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db.models import Count, Exists, OuterRef, Prefetch, Q
from django.utils import timezone
from django.utils.html import format_html
from django.utils.http import urlencode
from django.urls import reverse
from apps.core.utils import add_error
from apps.services.utils import get_available_services


# Миксины адмики
class ScheduleAdminMixin:
    """Миксин администраторских классов расписания мастера."""
    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """Показывает в выпадающем списке только активных мастеров."""
        if db_field.name == 'master':
            Master = apps.get_model('masters', 'Master')

            kwargs['queryset'] = Master.objects.filter(is_active=True).select_related('user')
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def get_readonly_fields(self, request, obj=None):
        """При редактировании связанная модель только для чтения."""
        if obj and self.readonly_fields:
            return self.readonly_fields
        return ()

class WorkScheduleInlineAdminMixin:
    """Миксин инлайн класса WorkScheduleInline."""
    def get_queryset(self, request):
        return super().get_queryset(request)\
            .select_related('master__user')


class MasterAdminMixin:
    """Миксин администраторского класса мастера."""
    def get_readonly_fields(self, request, obj=None):
        if not obj:
            return ('exceptions_link',)

        return ('user', 'exceptions_link')

    @admin.display(description='Исключения в расписании')
    def exceptions_link(self, obj):
        if not obj.pk:
            return '-'

        ScheduleException = apps.get_model('masters', 'ScheduleException')

        base_url = reverse(
            f"admin:{ScheduleException._meta.app_label}_"
            f"{ScheduleException._meta.model_name}_changelist"
        )
        url = f"{base_url}?{urlencode({'q': obj.user.email})}"

        return format_html("<a href='{}'>Показать исключения ({})</a>", url, obj.exceptions.count())

    @admin.display(description='Мастер', ordering='user__first_name')
    def master_name(self, obj):
        return obj.user.name_display

    @admin.display(description='Электронная почта', ordering='user__email')
    def master_email(self, obj):
        return obj.user.email

    @admin.display(description='Номер телефона', ordering='user__phone')
    def master_phone(self, obj):
        return obj.user.phone

    @admin.display(description='Статус пользователя', boolean=True, ordering='user__is_active')
    def user_is_active(self, obj):
        return obj.user.is_active


# Валидация моделей
class WorkingHoursMixin:
    """Валидация рабочих часов."""

    def clean_working_hours(self):
        """Валидация и очистка рабочих часов."""
        if self.is_working:
            errors = {}

            if not self.start_time:
                errors['start_time'] = 'Укажите время начала работы для рабочего дня.'

            if not self.end_time:
                errors['end_time'] = 'Укажите время окончания работы для рабочего дня.'

            if self.start_time and self.end_time and self.start_time >= self.end_time:
                errors['end_time'] = 'Время окончания работы должно быть позже времени начала.'

            if errors:
                raise ValidationError(errors)
        else:
            self.start_time = None
            self.end_time = None


class WorkScheduleValidationMixin:
    """Валидация WorkSchedule."""

    def clean_day_of_week(self):
        """Валидация рабочего дня мастера."""
        if not self.master_id or self.day_of_week is None:
            return

        WorkSchedule = apps.get_model('masters', 'WorkSchedule')

        work_schedule = WorkSchedule.objects.filter(
            master=self.master,
            day_of_week=self.day_of_week,
        ).exclude(pk=self.pk)

        if work_schedule.exists():
            raise ValidationError({
                'day_of_week': 'У мастера уже есть расписание на этот день недели.'
            })


class ScheduleExceptionValidationMixin:
    """Валидация ScheduleException."""

    def validate_no_active_appointments(self):
        """Проверяет отсутствие активных записей на дату."""
        if not self.master_id or not self.date:
            return
        if self.pk:
            return

        from apps.core.choices import StatusChoices
        Appointment = apps.get_model('appointments', 'Appointment')

        active_appointment = Appointment.objects.filter(
            master=self.master_id,
            start_datetime__date=self.date,
            status=StatusChoices.BOOKED,
        )

        if not active_appointment.exists():
            return

        if not self.is_working:
            # Выходной — блокируем, если есть записи
            count = active_appointment.count()
            raise ValidationError({
                'is_working': f"На {self.date:%d.%m.%Y} есть {count} активных записей. Сначала отмените их."
            })

        # Особые часы — проверяем, что все записи попадают в новый интервал
        if not self.start_time or not self.end_time:
            return

        conflicts = []
        for appointment in active_appointment:
            appointment_start_time = timezone.localtime(appointment.start_datetime).time()
            appointment_end_time = timezone.localtime(appointment.end_datetime).time()

            if appointment_start_time < self.start_time or appointment_end_time > self.end_time:
                conflicts.append(
                    f"{appointment_start_time:%H:%M}–{appointment_end_time:%H:%M}"
                )
        if conflicts:
            raise ValidationError({
                'start_time': f"На {self.date:%d.%m.%Y} есть активные записи, которые не попадают в указанный интервал: "
                              f"{', '.join(conflicts)}. Сначала отмените их."
            })


class MasterValidationMixin:
    """Миксин для валидации модели Мастера."""
    def clean_user(self):
        if not self.user_id:
            raise ValidationError('Заполните обязательные поля.')

        errors = {}
        if self.pk is None:
            self._validate_user_is_active(errors)
            self._validate_user_appointments(errors)
            self._validate_user_master(errors)
            self._validate_user_is_staff(errors)

        if errors:
            raise ValidationError(errors)

    def _validate_user_is_active(self, errors):
        """Проверка статуса активности пользователя."""
        if not self.user.is_active:
            add_error(errors, 'user', 'Пользователь должен быть активным.')

    def _validate_user_is_staff(self, errors):
        """Проверка админ не может быть мастером."""
        if self.user.is_staff:
            add_error(errors, 'user', 'Администратор не может быть мастером.')

    def _validate_user_appointments(self, errors):
        """Проверка отсутствия записей."""
        if self.user.appointments.exists():
            add_error(errors, 'user', 'Пользователь имеет записи на прием и не может быть мастером.')

    def _validate_user_master(self, errors):
        """Проверка, что у пользователя нет другого профиля мастера."""
        Master = apps.get_model('masters', 'Master')

        if Master.objects.filter(user=self.user).exclude(pk=self.pk).exists():
            add_error(errors, 'user', 'Этот пользователь уже является мастером.')


def get_available_masters(service=None):
    """
    Возвращает активных мастеров с предзагруженными активными услугами
    и их количеством. Если передан service — фильтрует по этой услуге.
    """
    Master = apps.get_model('masters', 'Master')

    active_services_prefetch = Prefetch(
        'services',
        queryset=get_available_services(with_category=False),
    )

    queryset = Master.objects.filter(is_active=True, user__is_active=True)\
        .annotate(active_services_count=Count('services', filter=Q(services__is_active=True, services__category__is_active=True)))\
            .prefetch_related(active_services_prefetch)\
                .order_by('user__first_name')


    if service is not None:
        provides_service = service.masters.filter(pk=OuterRef('pk'))
        queryset = queryset.filter(Exists(provides_service))

    return queryset