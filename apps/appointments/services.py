from django.apps import apps
from django.db import transaction
from django.http import QueryDict
from django.utils import timezone
from datetime import datetime
from apps.core.choices import StatusChoices
from apps.core.services import get_available_slots


Appointment = apps.get_model('appointments', 'Appointment')
Master = apps.get_model('masters', 'Master')
User = apps.get_model('users', 'User')


def get_params_for_book(query_dict: QueryDict) -> tuple[str | None, str | None, str | None]:
    """Получение параметров из request.POST или request.GET для записи на услугу."""
    service_id = query_dict.get('service_id')
    date_str = query_dict.get('date')
    time_str = query_dict.get('time')

    return service_id, date_str, time_str


def validate_params_for_book(service_id: str | None, date_str: str | None, time_str: str | None) -> list[str]:
    """Валидация обязательных параметров для записи на услугу."""
    errors = []

    if not service_id or not service_id.isdigit():
        errors.append('Услуга не выбрана.')

    if not date_str or not time_str:
        errors.append('Выберите дату и время.')

    return errors


def set_start_datetime(date_str, time_str):
    """Создание локального времени начала записи."""
    naive_dt = datetime.strptime(f"{date_str} {time_str}", '%Y-%m-%d %H:%M')
    start_datetime = timezone.make_aware(naive_dt, timezone.get_current_timezone())

    return start_datetime


def create_appointment(
    master, service, start_datetime,
    client=None, guest_name='', guest_phone=''
) -> tuple:
    """Создаёт запись с проверками. Возвращает tuple[Appointment | None, str | None]."""
    with transaction.atomic():
        Master.objects.select_for_update().get(pk=master.pk)
        error, available = get_available_slots(master, start_datetime.date(), service)

        if error:
            return None, error

        if start_datetime.time() not in available:
            return None, 'Это время недоступно для записи.'

        end_datetime = start_datetime + service.duration

        overlapping = Appointment.objects.filter(
            master=master,
            start_datetime__lt=end_datetime,
            end_datetime__gt=start_datetime,
            status=StatusChoices.BOOKED
        ).exists()

        if not overlapping:
            # Создаём запись
            appointment = Appointment.objects.create(
                client=client,
                master=master,
                service=service,
                start_datetime=start_datetime,
                guest_name=guest_name,
                guest_phone=guest_phone
            )
            return appointment, None

        return None, 'Это время только что заняли. Попробуйте другое.'
