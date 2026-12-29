from django.db import models
from django.conf import settings

from apps.core.choices import WeekdaysChoices
from .utils import (
    WorkingHoursMixin,
    WorkScheduleValidationMixin,
    ScheduleExceptionValidationMixin,
    MasterValidationMixin
)


class MasterManager(models.Manager):
    """Менеджер, который всегда подгружает пользователя"""

    def get_queryset(self):
        return super().get_queryset().select_related('user')


class Master(MasterValidationMixin, models.Model):
    """Профиль мастера (OneToOne к User)."""
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='master_profile',
        verbose_name='Пользователь',
    )
    services = models.ManyToManyField(
        'services.Service',
        blank=True,
        related_name='masters',
        verbose_name='Услуги'
    )
    bio = models.TextField(blank=True, verbose_name='О себе')
    photo = models.ImageField(
        upload_to='masters/',
        blank=True,
        verbose_name='Фото'
    )
    is_active = models.BooleanField(default=True, verbose_name='Статус мастера')

    objects = MasterManager()

    class Meta:
        verbose_name = 'Мастер'
        verbose_name_plural = 'Мастера'

    def __str__(self):
        return self.user.name_display

    def clean(self):
        super().clean()
        self.clean_user()

    @property
    def is_available(self):
        """Мастер доступен для записи."""
        return self.is_active and self.user.is_active


class WorkSchedule(WorkingHoursMixin, WorkScheduleValidationMixin, models.Model):
    """Регулярное расписание мастера (по дням недели)."""
    master = models.ForeignKey(
        Master,
        on_delete=models.CASCADE,
        related_name='schedule',
        verbose_name='Мастер'
    )
    start_time = models.TimeField(verbose_name='Начало работы', blank=True, null=True)
    end_time = models.TimeField(verbose_name='Конец работы', blank=True, null=True)
    day_of_week = models.PositiveSmallIntegerField(
        choices=WeekdaysChoices.choices,
        verbose_name='День недели'
    )
    is_working = models.BooleanField(default=True, verbose_name='Рабочий день')

    class Meta:
        verbose_name = 'Рабочее расписание'
        verbose_name_plural = 'Рабочие расписания'
        ordering = ['master', 'day_of_week']
        constraints = [
            models.UniqueConstraint(
                fields=['master', 'day_of_week'],
                name='unique_master_day_of_week'
            )
        ]

    def clean(self):
        super().clean()
        self.clean_working_hours()
        self.clean_day_of_week()

    def __str__(self):
        day_of_week_name = self.get_day_of_week_display()
        master_name = self.master.user.name_display

        if self.is_working and self.start_time and self.end_time:
            return f"{master_name} - {day_of_week_name}: {self.start_time:%H:%M}-{self.end_time:%H:%M}."
        if self.is_working:
            return f"{master_name} - {day_of_week_name}: (время не указано)."
        return f"{master_name} - {day_of_week_name}: Выходной."

    @property
    def is_working_display(self):
        return 'Рабочий' if self.is_working else 'Выходной'


class ScheduleException(WorkingHoursMixin, ScheduleExceptionValidationMixin, models.Model):
    """Исключение в расписании мастера (выходной или особые часы на дату)."""
    master = models.ForeignKey(
        Master,
        on_delete=models.CASCADE,
        related_name='exceptions',
        verbose_name='Мастер'
    )
    date = models.DateField(verbose_name='Дата')
    start_time = models.TimeField(verbose_name='Начало работы', blank=True, null=True)
    end_time = models.TimeField(verbose_name='Конец работы', blank=True, null=True)
    is_working = models.BooleanField(
        default=False,
        verbose_name='Рабочий день',
        help_text='Если выключено — выходной. Если включено — особые часы.'
    )
    reason = models.CharField(max_length=100, blank=True, verbose_name='Причина')

    class Meta:
        verbose_name = 'Исключение в расписании'
        verbose_name_plural = 'Исключения в расписании'
        ordering = ['master', '-date']
        constraints = [
            models.UniqueConstraint(
                fields=['master', 'date'],
                name='unique_master_date'
            )
        ]

    def delete(self, *args, **kwargs):
        self.validate_can_delete()
        return super().delete(*args, **kwargs)

    def clean(self):
        super().clean()
        self.clean_working_hours()
        self.validate_can_create()

    def __str__(self):
        master_name = self.master.user.name_display

        if self.is_working and self.start_time and self.date and self.start_time and self.end_time:
            return f"{master_name} — {self.date:%d.%m.%Y}: {self.start_time:%H:%M}–{self.end_time:%H:%M}"
        if self.is_working:
            return f"{master_name}: (время не указано)."
        if self.date:
            return f"{master_name} - {self.date:%d.%m.%Y}: Выходной."
        return f"{master_name}: Выходной."

    @property
    def is_working_display(self):
        return 'Рабочий' if self.is_working else 'Выходной'
