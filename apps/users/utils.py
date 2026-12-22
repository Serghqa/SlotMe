from django import forms
from django.apps import apps
from django.core.exceptions import ValidationError
from django.core.signing import TimestampSigner, SignatureExpired, BadSignature
from django.contrib.admin import SimpleListFilter
from django.db.models import Q


class BootstrapFormMixin:
    """
    Миксин для добавления классов Bootstrap к полям формы,
    атрибутов autocomplete и отображения ошибок валидации.
    """
    AUTOCOMPLETE_MAP = {
        'first_name': 'given-name',
        'guest_name': 'given-name',
        'last_name': 'family-name',
        'email': 'email',
        'username': 'username',
        'phone': 'tel',
        'guest_phone': 'tel',
        'password': 'current-password',
        'old_password': 'current-password',
        'password1': 'new-password',
        'password2': 'new-password',
        'new_password1': 'new-password',
        'new_password2': 'new-password',
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            widget = field.widget

            # 1. Проставляем стандартный autocomplete для автозаполнения браузером
            if name in self.AUTOCOMPLETE_MAP:
                widget.attrs.setdefault('autocomplete', self.AUTOCOMPLETE_MAP[name])

            # 2. Добавляем CSS-классы Bootstrap, если класс ещё не задан вручную
            if 'class' not in widget.attrs:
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
        # 1. Права — только при is_staff=True
        if not self.is_staff:
            if self.is_superuser:
                raise ValidationError({
                    'is_superuser': 'Нельзя назначить superuser без Статуса персонала.'
                })

        # 2. Права (is_staff/is_superuser) — нельзя мастеру/клиенту с записями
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
