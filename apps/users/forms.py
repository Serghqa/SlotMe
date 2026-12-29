from django import forms
from django.apps import apps
from django.contrib.auth.forms import (
    UserCreationForm,
    UserChangeForm,
    AuthenticationForm,
    PasswordResetForm,
    SetPasswordForm,
    PasswordChangeForm
)
from django.core.exceptions import ValidationError
from phonenumber_field.formfields import PhoneNumberField

from .utils import BootstrapFormMixin
from .models import User


class UserPasswordResetForm(BootstrapFormMixin, PasswordResetForm):
    """Форма для сброса пароля пользователя."""
    pass


class UserSetPasswordForm(BootstrapFormMixin, SetPasswordForm):
    """Форма для установки нового пароля пользователя."""
    pass


class UserPasswordChangeForm(BootstrapFormMixin, PasswordChangeForm):
    """Форма для изменения пароля пользователя."""
    pass


class LoginForm(BootstrapFormMixin, AuthenticationForm):
    """Форма аутентификации пользователя."""
    username = forms.EmailField(
        label='Электронная почта',
        widget=forms.EmailInput(attrs={
            'autofocus': True,
            'placeholder': 'example@mail.com',
        })
    )
    password = forms.CharField(
        label='Пароль',
        widget=forms.PasswordInput(attrs={
            'placeholder': 'Введите пароль',
        })
    )


class RegistrationForm(BootstrapFormMixin, UserCreationForm):
    """Форма регистрации пользователя."""
    email = forms.EmailField(
        required=True,
        label='Электронная почта',
        widget=forms.EmailInput(attrs={
            'autofocus': True,
            'placeholder': 'example@mail.com',
        })
    )
    phone = PhoneNumberField(
        required=True,
        label='Телефон',
        widget=forms.TextInput(attrs={
            'placeholder': '+7 (999) 999-99-99',
        })
    )
    first_name = forms.CharField(
        max_length=30,
        required=True,
        label='Имя',
        widget=forms.TextInput(attrs={
            'placeholder': 'Введите имя',
        })
    )

    class Meta:
        model = User
        fields = ('email', 'first_name', 'phone')

    def clean_email(self):
        email = self.cleaned_data.get('email')
        if email:
            email = email.lower()
            if User.objects.filter(email=email).exists():
                raise ValidationError('Пользователь с таким email уже зарегистрирован.')
        return email


class AdminUserCreationForm(UserCreationForm):
    """Форма создания пользователя в админке."""
    class Meta:
        model = User
        fields = ('email', 'first_name', 'phone')


class AdminUserChangeForm(UserChangeForm):
    """Форма изменения пользователя в админке."""
    class Meta:
        model = User
        fields = (
            'email', 'first_name', 'phone', 'is_active', 'is_staff',
            'is_superuser', 'groups', 'user_permissions',
        )

    def clean(self):
        cleaned_data = super().clean()
        is_staff = cleaned_data.get('is_staff')
        is_superuser = cleaned_data.get('is_superuser')
        groups = cleaned_data.get('groups')
        user_permissions = cleaned_data.get('user_permissions')

        # 1. Права — только при is_staff=True
        if not is_staff:
            if is_superuser:
                raise ValidationError({
                    'is_superuser': 'Нельзя назначить superuser без Статуса персонала.'
                })
            if (groups and groups.exists()) or (user_permissions and user_permissions.exists()):
                raise ValidationError({
                    'is_staff': 'Нельзя назначать группы/разрешения без Статуса персонала.'
                })

        # 2. is_staff (и права) — нельзя мастеру/клиенту с записями
        has_perms = (
            is_staff
            or is_superuser
            or (groups and groups.exists())
            or (user_permissions and user_permissions.exists())
        )
        if has_perms and self.instance.pk:
            Master = apps.get_model('masters', 'Master')
            if Master.objects.filter(user=self.instance).exists():
                raise ValidationError({
                    'is_staff': 'Пользователь имеет профиль мастера и не может быть администратором.'
                })
            Appointment = apps.get_model('appointments', 'Appointment')
            if Appointment.objects.filter(client=self.instance).exists():
                raise ValidationError({
                    'is_staff': 'Пользователь имеет записи как клиент и не может быть администратором.'
                })

        return cleaned_data


class ProfileEditForm(BootstrapFormMixin, forms.ModelForm):
    """Форма редактирования профиля."""
    class Meta:
        model = User
        fields = ('first_name', 'phone', 'email')

    def clean_email(self):
        email = self.cleaned_data.get('email', '').lower()
        if email and User.objects.filter(email=email).exclude(pk=self.instance.pk).exists():
            raise ValidationError('Этот email уже занят.')
        return email
