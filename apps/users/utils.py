from django import forms
from django.apps import apps
from django.core.exceptions import ValidationError
from django.core.signing import TimestampSigner, SignatureExpired, BadSignature
from django.contrib.admin import SimpleListFilter
from django.db.models import Q


class BootstrapFormMixin:
    """
    Миксин для добавления классов Bootstrap к полям формы и отображения ошибок.
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if 'class' in widget.attrs:
                continue

            if isinstance(widget, (forms.CheckboxInput, forms.RadioSelect)):
                widget.attrs['class'] = 'form-check-input'
            elif isinstance(widget, forms.Select):
                widget.attrs['class'] = 'form-select'
            else:
                widget.attrs['class'] = 'form-control'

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
    # Права (is_staff/is_superuser) — нельзя мастеру/клиенту с записями
        if self.is_staff or self.is_superuser:
            if self.pk:
                Master = apps.get_model('masters', 'Master')
                if Master.objects.filter(user=self).exists():
                    raise ValidationError({
                        'is_staff': 'Пользователь имеет профиль мастера и не может быть администратором.'
                    })
                Appointment = apps.get_model('appointments', 'Appointment')
                if Appointment.objects.filter(client=self).exists():
                    raise ValidationError({
                        'is_staff': 'Пользователь имеет записи как клиент и не может быть администратором.'
                    })


def make_email_change_token(user, new_email):
    """
    Создает токен для подтверждения смены email.
    """
    signer = TimestampSigner()
    value = f"{user.pk}:{new_email}"
    token = signer.sign(value)
    return token


def parse_email_change_token(token, max_age=3600):
    """
    Разбирает токен для подтверждения смены email.
    Возвращает кортеж (user_id, new_email) или (None, None) если токен недействителен.
    """
    signer = TimestampSigner()
    try:
        value = signer.unsign(token, max_age=max_age)
        user_id, new_email = value.split(':', 1)
        return int(user_id), new_email
    except (SignatureExpired, BadSignature, ValueError):
        return None, None
