from django.apps import apps
from django.core.exceptions import ValidationError
from django.contrib.admin import SimpleListFilter
from django.db.models import Q


class BootstrapFormMixin:
    """
    Миксин для добавления классов Bootstrap к полям формы и отображения ошибок.
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if 'class' not in field.widget.attrs:
                field.widget.attrs['class'] = 'form-control'

    def add_error(self, field, error):
        super().add_error(field, error)
        if field and field in self.fields:
            widget = self.fields[field].widget
            css = widget.attrs.get('class', '')
            if 'is-invalid' not in css:
                widget.attrs['class'] = f"{css} is-invalid".strip()


class UserRoleFilter(SimpleListFilter):
    title = 'Роль'
    parameter_name = 'role'

    def lookups(self, request, model_admin):
        return (
            ('master', 'Мастер'),
            ('client', 'Клиент'),
            ('admin', 'Админ')
        )

    def queryset(self, request, queryset):
        value = self.value()
        if value == 'master':
            return queryset.filter(master_profile__isnull=False).exclude(
                Q(is_staff=True) | Q(is_superuser=True)
            )
        if value == 'client':
            return queryset.filter(master_profile__isnull=True).exclude(
                Q(is_staff=True) | Q(is_superuser=True)
            )
        if value == 'admin':
            return queryset.filter(Q(is_staff=True) | Q(is_superuser=True))

        return queryset


class UserValidationMixin:
    """Валидация модели User."""
    def clean_user(self):
        if self.is_staff or self.is_superuser:
            if self.pk:
                Master = apps.get_model('masters', 'Master')
                if Master.objects.filter(user=self).exists():
                    raise ValidationError({'is_staff': 'Пользователь имеет профиль мастера и не может быть админом.'})

                Appointment = apps.get_model('appointments', 'Appointment')
                if Appointment.objects.filter(client=self).exists():
                    raise ValidationError({'is_staff': 'Пользователь имеет записи как клиент и не может быть админом.'})
