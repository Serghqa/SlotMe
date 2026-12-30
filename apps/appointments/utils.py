from django.apps import apps
from django.utils import timezone
from django.core.exceptions import ValidationError

from apps.core.choices import StatusChoices, WeekdaysChoices
from apps.core.utils import add_error


class AppointmentValidationMixin:
    """Миксин для комплексной валидации Appointment в Django-Admin."""
    def clean_appointment(self):
        """
        Точка входа валидации. Запускает нужный набор проверок в зависимости
        от того, создаётся запись или обновляется.
        """
        errors = {}

        guest_fields = [self.guest_name, self.guest_phone]
        client_fields = [self.client_id]
        base_fields = {self.master_id, self.service_id, self.start_datetime}

        has_client = all(client_fields)
        has_guest = any(guest_fields)

        if has_client and has_guest:
            raise ValidationError('Нельзя указать и клиента, и данные гостя одновременно.')

        if not has_client and not has_guest:
            raise ValidationError('Укажите клиента или данные гостя.')

        if not all(base_fields):
            raise ValidationError('Заполните обязательные поля.')

        AppointmentModel = apps.get_model('appointments', 'Appointment')

        if not self.pk:
            if has_client:
                self._validate_user(errors)
            else:
                self._validate_guest(errors)
            self._validate_master(errors)
            self._validate_service(errors)
            self._validate_master_service(errors)
            self._validate_status_create(errors)
            self._validate_not_past_time(errors)
            if 'start_datetime' not in errors:
                self._validate_master_time_availability(errors, AppointmentModel)
        else:
            if has_guest:
                self._validate_guest(errors)
            self._validate_status_update(errors, AppointmentModel)

        if errors:
            raise ValidationError(errors)

    def _validate_guest(self, errors):
        if not self.guest_name:
            add_error(errors, 'guest_name', 'Укажите имя гостя.')
        if not self.guest_phone:
            add_error(errors, 'guest_phone', 'Укажите телефон гостя.')

    def _validate_user(self, errors):
        """
        Проверяет, что клиент может быть записан на приём.
        """
        is_admin = self.client.is_staff
        is_master = self.client.is_master
        user_name = self.client.name_display
        if is_admin or is_master:
            text_error = f"Пользователь {user_name} является сотрудником и не может быть записан."
            add_error(errors, 'client', text_error)

        if not self.client.is_active:
            text_error = f"Пользователь {user_name} не активный."
            add_error(errors, 'client', text_error)

    def _validate_service(self, errors):
        """
        Проверяет, что услуга и категория активны.
        """
        if not self.service.is_active:
            text_error = f"Услуга {self.service.name} неактивна."
            add_error(errors, 'service', text_error)

        if not self.service.category.is_active:
            text_error = f"Категория {self.service.category.name}, к которой относится услуга {self.service.name}, неактивна."
            add_error(errors, 'service', text_error)

    def _validate_master(self, errors):
        """
        Проверяет, что мастер активен.
        """
        if not self.master.is_active or not self.master.user.is_active:
            text_error = f"Мастер {self.master.user.name_display} неактивен."
            add_error(errors, 'master', text_error)

    def _validate_master_service(self, errors):
        """
        Проверяет, что выбранный мастер действительно предоставляет
        выбранную услугу.
        """
        if not self.master.services.filter(id=self.service_id).exists():
            text_error = f"Мастер {self.master.user.name_display} не предоставляет услугу {self.service.name}."
            add_error(errors, 'service', text_error)

    def _validate_status_create(self, errors):
        """
        Проверяет, что новая запись создаётся только в статусе booked.
        """
        if self.status != StatusChoices.BOOKED:
            text_error = f"Новая запись может быть только в статусе {StatusChoices.BOOKED.label}."
            add_error(errors, 'status', text_error)

    def _validate_not_past_time(self, errors):
        """
        Проверяет, что время начала записи не находится в прошлом.
        """
        if self.is_past:
            add_error(errors, 'start_datetime', 'Нельзя создать запись на прошедшее время.')

    def _validate_status_update(self, errors, appontment_model):
        """
        Проверяет допустимость смены статуса существующей записи.
        """
        # Для существующей записи проверяем переходы
        # Сначала получаем старый статус из базы данных, чтобы сравнить его с новым статусом.
        old_status = appontment_model.objects.only('status').get(pk=self.pk).status

        # 'cancelled' можно установить только для будущих записей
        if self.is_cancelled and self.is_past:
            add_error(errors, 'status', 'Отменить запись можно только до её начала.')
            return

        # Проверяем, что поле "Причина отмены" заполнено только для отменённых записей
        if not self.is_cancelled and self.cancel_reason:
            add_error(errors, 'cancel_reason', 'Причина отмены может быть указана только для отменённых записей.')
            return

        # Нельзя менять статус отменённой записи
        if old_status == StatusChoices.CANCELLED and not self.is_cancelled:
            add_error(errors, 'status', 'Нельзя менять статус отмененной записи.')
            return

        # Статус completed можно изменить толко на no_show и наоборот
        if old_status in [StatusChoices.COMPLETED, StatusChoices.NO_SHOW] and \
            self.status not in [StatusChoices.COMPLETED, StatusChoices.NO_SHOW]:
            text_error = (
                f"Завершённая запись может быть только {StatusChoices.COMPLETED.label} или {StatusChoices.NO_SHOW.label}"
            )
            add_error(errors, 'status', text_error=text_error)
            return

        # Запрещаем 'completed', 'no_show' для будущих записей
        if self.status in [StatusChoices.COMPLETED, StatusChoices.NO_SHOW] and not self.is_past:
            text_error = (
                f"Статус {self.status.label} можно установить только для прошедших записей."
            )
            add_error(errors, 'status', text_error)
            return

    def _validate_master_time_availability(self, errors, appontment_model):
        """
        Проверяет, что запись укладывается в рабочее время мастера
        и не пересекается с другими активными записями.
        """
        start_local = timezone.localtime(self.start_datetime)
        end = self.start_datetime + self.service.duration
        end_local = timezone.localtime(end)

        booking_date = start_local.date()
        booking_start_time = start_local.time()
        booking_end_time = end_local.time()

        # Проверка 1: График работы (Исключения имеют приоритет над базовым расписанием)
        exception = self.master.exceptions.filter(date=booking_date).first()
        work_start, work_end = None, None
        reason = None

        if exception:
            if not exception.is_working:
                reason = exception.reason or 'Выходной'
                text_error = f"{booking_date:%d.%m.%Y} - мастер не работает. Причина: {reason}"
                add_error(errors, 'start_datetime', text_error)
                return
            reason = exception.reason or 'Особые часы'
            work_start, work_end = exception.start_time, exception.end_time # Получаем особые часы для этого дня
        else:
            # Если исключений нет, ищем регулярный график на этот день недели
            day_of_week = booking_date.weekday()
            schedule = self.master.schedule.filter(day_of_week=day_of_week).first()

            if not schedule or not schedule.is_working:
                text_error=f"{booking_date:%d.%m.%Y} ({WeekdaysChoices(day_of_week).label}) — нерабочий день."
                add_error(errors, 'start_datetime', text_error)
                return
            work_start, work_end = schedule.start_time, schedule.end_time

        # Проверяем, укладывается ли запись в рабочие часы (учитывая пустые значения)
        if not work_start or not work_end:
            add_error(errors, 'start_datetime', 'Для этого дня у мастера не настроены рабочие часы.')
            return

        if not (work_start <= booking_start_time and work_end >= booking_end_time):
            text_error = (
                f"Запись выходит за рамки рабочего времени мастера в этот день ({work_start:%H:%M} – {work_end:%H:%M})."
                f" {reason if reason else 'Нерабочие часы.'}"
            )
            add_error(errors, 'start_datetime', text_error)
            return

        # Проверка 2: Наложение на другие существующие записи мастера
        overlapping = appontment_model.objects.filter(
            master=self.master,
            start_datetime__lt=end,
            end_datetime__gt=self.start_datetime
        ).exclude(status=StatusChoices.CANCELLED).order_by('start_datetime')

        if overlapping.exists():
            # Формируем список всех конфликтов
            conflict_lines = []
            for conflict in overlapping:
                conflict_start = timezone.localtime(conflict.start_datetime)
                conflict_end = timezone.localtime(conflict.end_datetime)
                conflict_lines.append(
                    f"({conflict_start:%H:%M} – {conflict_end:%H:%M})"
                )

            text_error='Следующее время занято: ' + ', '.join(conflict_lines)
            add_error(errors, 'start_datetime', text_error)
