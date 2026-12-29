from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower
from phonenumber_field.modelfields import PhoneNumberField

from .utils import UserValidationMixin


class CustomUserManager(BaseUserManager):
    """Менеджер для модели User (email вместо username)."""
    def create_user(self, email, first_name, phone, password=None, **extra_fields):
        """Создаёт обычного пользователя."""
        if not email:
            raise ValueError('Email является обязательным полем')
        if not first_name:
            raise ValueError('Имя является обязательным полем')
        if not phone:
            raise ValueError('Телефон является обязательным полем')

        email = self.normalize_email(email).lower()

        user = self.model(
            email=email,
            first_name=first_name,
            phone=phone,
            **extra_fields
        )
        user.set_password(password)
        user.save(using=self.db)

        return user

    def create_superuser(self, email, first_name, phone, password=None, **extra_fields):
        """Создаёт суперпользователя (is_staff=True, is_superuser=True, is_active=True)."""
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)

        if extra_fields.get('is_staff') is not True:
            raise ValueError('Суперпользователь должен иметь is_staff=True.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('Суперпользователь должен иметь is_superuser=True.')

        return self.create_user(email, first_name, phone, password, **extra_fields)

class User(UserValidationMixin, AbstractUser):
    """Кастомная модель пользователя."""
    username = None
    email = models.EmailField(unique=True, verbose_name='Электронная почта')
    phone = PhoneNumberField(unique=True, verbose_name='Телефон')
    first_name = models.CharField(max_length=30, verbose_name='Имя')

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['first_name', 'phone']

    objects = CustomUserManager() # type: ignore[assignment]

    class Meta:
        verbose_name = 'Пользователь'
        verbose_name_plural = 'Пользователи'
        constraints = [
            models.UniqueConstraint(
                Lower('email'),
                name='unique_user_email',
                violation_error_message='Пользователь с таким email уже существует.'
            ),
            models.UniqueConstraint(
                'phone',
                name='unique_user_phone',
                violation_error_message='Пользователь с таким телефоном уже зарегистрирован.'
            ),
        ]

    def __str__(self):
        return self.name_display or 'Без имени'

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.lower()
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        self.clean_user()

    @property
    def name_display(self):
        return self.first_name

    @property
    def phone_display(self):
        return self.phone.as_national

    @property
    def is_master(self):
        return (
            hasattr(self, 'master_profile')
            and not self.is_staff
            and not self.is_superuser
        )

    @property
    def is_active_master(self):
        return (
            self.is_master
            and self.master_profile.is_active
        )

    @property
    def is_client(self):
        return (
            not self.is_master
            and not self.is_staff
            and not self.is_superuser
        )
