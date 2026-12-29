from datetime import time, timedelta
from django.apps import apps
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db.models import Count, Exists, OuterRef, Prefetch, Q, ProtectedError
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


class ScheduleExceptionAdminMixin:
    """Миксин администраторского класса ScheduleExceptionAdmin."""
    def get_deleted_objects(self, objs, request):
        deleted_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )

        for obj in objs:
            try:
                obj.validate_can_delete()
            except ProtectedError as e:
                for app in e.protected_objects:
                    url = reverse('admin:appointments_appointment_change', args=[app.pk])
                    protected.append(
                        format_html('<a href="{}">{}</a>', url, str(app))
                    )

        return deleted_objects, model_count, perms_needed, protected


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
    def _get_active_appointments_for_date(self):
        """Возвращает список активных записей мастера на дату исключения."""
        if not self.master_id or not self.date:
            return []

        from apps.core.choices import StatusChoices
        Appointment = apps.get_model('appointments', 'Appointment')

        return list(
            Appointment.objects.filter(
                master_id=self.master_id,
                start_datetime__date=self.date,
                status=StatusChoices.BOOKED,
            )
        )

    @staticmethod
    def _format_conflicts(appointment_start_time: time, appointment_end_time: time):
        """Строковое представление конфликта."""
        return f"{appointment_start_time:%H:%M}–{appointment_end_time:%H:%M}"

    def _get_conflicts(self, appointments, del_exc=False):
        """
        Возвращает кортеж списков:
            --conflicts: список строк времени конфликта.
            --blocking_appointments: запись блокирующая создание исключения.
        """
        conflicts = []
        blocking_appointments = []

        for appointment in appointments:
            appointment_start_time = timezone.localtime(appointment.start_datetime).time()
            appointment_end_time = timezone.localtime(appointment.end_datetime).time()
            if del_exc:
                if appointment_start_time < self.end_time and appointment_end_time > self.start_time:
                    blocking_appointments.append(appointment)
                    conflicts.append(self._format_conflicts(appointment_start_time, appointment_end_time))
            else:
                if appointment_start_time < self.start_time or appointment_end_time > self.end_time:
                    blocking_appointments.append(appointment)
                    conflicts.append(self._format_conflicts(appointment_start_time, appointment_end_time))

        return conflicts, blocking_appointments

    def validate_can_create(self):
        """Проверяет совместимость активных записей при создании и редактировании исключения."""
        appointments = self._get_active_appointments_for_date()

        if not appointments:
            return

        if not self.is_working:
            # Выходной — блокируем, если есть записи
            raise ValidationError({
                'is_working': (
                    f"На {self.date:%d.%m.%Y} есть {len(appointments)} активных записей. "
                    f"Сначала отмените или перенесите их."
                )
            })

        # Особые часы — проверяем, что все записи попадают внутрь нового интервала
        if not self.start_time or not self.end_time:
            return

        conflicts, _ = self._get_conflicts(appointments)
        if conflicts:
            raise ValidationError({
                'start_time': f"На {self.date:%d.%m.%Y} есть активные записи, которые не попадают в указанный интервал: "
                              f"{', '.join(conflicts)}. Сначала отмените или перенесите их."
            })

    def validate_can_delete(self):
        """Запрещает удаление исключения, если на эту дату/интервал есть активные записи."""
        if not self.is_working or not self.start_time or not self.end_time:
            return

        appointments = self._get_active_appointments_for_date()
        if not appointments:
            return

        conflicts, blocking_appointments = self._get_conflicts(appointments, True)

        if blocking_appointments:
            raise ProtectedError(
                f"На {self.date:%d.%m.%Y} есть активные записи, которые попадают в указанный интервал: "
                f"{', '.join(conflicts)}. Сначала отмените или перенесите их.",
                set(blocking_appointments)
            )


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
    # Мастера только с активными услугами (хотя бы одна)
    has_active_services = get_available_services(with_category=False)\
        .filter(masters=OuterRef('pk'))

    queryset = Master.objects.filter(is_active=True, user__is_active=True)\
        .filter(Exists(has_active_services))\
            .annotate(active_services_count=Count('services', filter=Q(services__is_active=True, services__category__is_active=True)))\
                .prefetch_related(active_services_prefetch)\
                    .order_by('user__first_name')


    if service is not None:
        provides_service = service.masters.filter(pk=OuterRef('pk'))
        queryset = queryset.filter(Exists(provides_service))

    return queryset

def get_working_dates(master, start_date=None, days_ahead=15) -> list[str]:
    """Возвращает список рабочих дат мастера в пределах горизонта."""
    if start_date is None:
        start_date = timezone.localdate()

    end_date = start_date + timedelta(days=days_ahead - 1)

    schedules = {
        schedule.day_of_week: schedule
        for schedule in master.schedule.filter(is_working=True)
    }
    exceptions = {
        schedule_exc.date: schedule_exc
        for schedule_exc in master.exceptions.filter(
            date__gte=start_date,
            date__lte=end_date,
        )
    }

    working_dates = []
    for offset in range(days_ahead):
        day_check = start_date + timedelta(days=offset)
        schedule_exception = exceptions.get(day_check)

        if schedule_exception:
            if schedule_exception.is_working:
                working_dates.append(day_check.isoformat())
        elif day_check.weekday() in schedules:
            working_dates.append(day_check.isoformat())

    return working_dates
