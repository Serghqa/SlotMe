from django.core.validators import MinValueValidator
from django.db import models
from datetime import timedelta
from typing import Tuple


class Service(models.Model):
    """Услуга мастера."""
    name = models.CharField(max_length=100, verbose_name='Название')
    description = models.TextField(blank=True, verbose_name='Описание')
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
        verbose_name='Стоимость'
    )
    duration = models.DurationField(
        verbose_name='Длительность',
        help_text='Пример: 1:30:00 — полтора часа',
        validators=[MinValueValidator(timedelta(minutes=1))]
    )
    is_active = models.BooleanField(default=True, verbose_name='Активна')
    category = models.ForeignKey(
        'Category',
        on_delete=models.PROTECT,
        related_name='services',
        verbose_name='Категория'
    )

    class Meta:
        verbose_name = 'Услуга'
        verbose_name_plural = 'Услуги'
        ordering = ['name']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(duration__gt=timedelta(minutes=0)),
                name='duration_positive',
                violation_error_message='Длительность должна быть положительной',
            ),
            models.CheckConstraint(
                condition=models.Q(price__gte=0),
                name='price_non_negative',
                violation_error_message='Стоимость не может быть отрицательной',
            ),
        ]

    def get_hours_and_minutes(self) -> Tuple[int, int]:
        total_seconds = int(self.duration.total_seconds())
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        return hours, minutes

    @property
    def duration_display(self):
        hours, minutes = self.get_hours_and_minutes()
        return f"{hours:02d} ч. {minutes:02d} мин."

    @property
    def price_display(self):
        if self.price % 1 == 0:
            return f"{int(self.price)} ₽"
        return f"{self.price} ₽"

    def __str__(self):
        return f"{self.name} {self.duration_display} {self.price_display}"


class Category(models.Model):
    """Категория услуг."""
    name = models.CharField(max_length=100, verbose_name='Название')
    slug = models.SlugField(unique=True, verbose_name='Слаг')
    is_active = models.BooleanField(default=True, verbose_name='Активна')

    class Meta:
        verbose_name = 'Категория'
        verbose_name_plural = 'Категории'
        ordering = ['name']

    def __str__(self):
        return self.name
