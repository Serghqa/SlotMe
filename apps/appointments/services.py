from django.apps import apps
from django.conf import settings
from django.db import transaction, DatabaseError, IntegrityError
from django.http import QueryDict
from django.shortcuts import get_object_or_404
from django.utils import timezone
from datetime import datetime
from apps.core.choices import StatusChoices
from apps.core.services import get_available_slots
from apps.core.utils import get_url_with_params
from apps.services.utils import get_available_services


Appointment = apps.get_model('appointments', 'Appointment')
Master = apps.get_model('masters', 'Master')
User = apps.get_model('users', 'User')

MAX_ACTIVE_APPOINTMENTS = getattr(
    settings, 'MAX_ACTIVE_APPOINTMENTS', 3
)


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


def check_appointment_limit(client=None, guest_phone='') -> tuple[bool, str]:
    """
    Проверяет, не превышен ли лимит активных (будущих) записей.

    Лимит един для всех — MAX_ACTIVE_APPOINTMENTS (по умолчанию 3).
    Считаются только записи со статусом BOOKED и start_datetime >= now.

    Args:
        client: экземпляр User (для авторизованного клиента) или None.
        guest_phone: телефон гостя (строка) или ''.

    Returns:
        tuple[bool, str]:
        - (True, '') — лимит не превышен, можно записываться.
        - (False, error_message) — лимит превышен, текст ошибки для пользователя.
    """
    if client is not None:
        queryset = Appointment.objects.filter(client=client)
        who = 'У вас'
    elif guest_phone:
        queryset = Appointment.objects.filter(guest_phone=guest_phone)
        who = 'На этот телефон'
    else:
        return True, ''

    active_count = queryset.filter(
        status=StatusChoices.BOOKED,
        start_datetime__gte=timezone.now(),
    ).count()

    if active_count >= MAX_ACTIVE_APPOINTMENTS:
        return False, (
            f'{who} уже {active_count} активных записей. '
            f'Максимум — {MAX_ACTIVE_APPOINTMENTS}. '
            f'Отмените одну из них, чтобы записаться снова.'
        )
    return True, ''


def create_appointment(
    master, service, start_datetime,
    client=None, guest_name='', guest_phone=''
) -> tuple:
    """
    Создаёт запись с проверками (транзакция, select_for_update, слоты, пересечения).

    Args:
        master: экземпляр Master.
        service: экземпляр Service.
        start_datetime: aware datetime начала записи.
        client: экземпляр User (для зарегистрированного клиента) или None.
        guest_name: имя гостя (для гостевой записи).
        guest_phone: телефон гостя (для гостевой записи).

    Returns:
        tuple[Appointment | None, str | None]:
        - (appointment, None) — при успехе.
        - (None, error_message) — при ошибке.
    """
    try:
        with transaction.atomic():
            master = Master.objects.select_for_update().get(pk=master.pk)

            if not master.is_available:
                return None, 'Мастер недоступен для записи.'

            if not service.is_active or not service.category.is_active:
                return None, 'Услуга недоступна для записи.'

            if not master.services.filter(id=service.id).exists():
                return None, 'Мастер не оказывает эту услугу.'

            # --- Лимит активных записей ---
            can_book, error = check_appointment_limit(client=client, guest_phone=guest_phone)
            if not can_book:
                return None, error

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
    except IntegrityError:
        return None, 'Это время только что заняли. Попробуйте другое.'

    except DatabaseError:
        return None, 'Ошибка базы данных. Попробуйте позже.'


def prepare_booking_context(request, master_id, viewname='masters:master_detail'):
    """
    Общая валидация параметров записи и получение объектов (мастер, услуга).

    Читает service_id / date / time из request.POST (если POST) или request.GET.
    Проверяет обязательные параметры, формат даты/времени, «не в прошлом».
    Если ошибки — возвращает их списком, context пустой, redirect_url — fallback.

    Возвращает:
        tuple[list[str], dict, str]:
        - errors: список строк ошибок (пусто — если всё ок).
        - context: dict с master, service, date, time, start_datetime.
        - redirect_url: URL для редиректа (fallback, всегда).
    """
    data = {}
    url_kwargs = {'master_id': master_id}
    source = request.POST if request.method == 'POST' else request.GET
    service_id, date_str, time_str = get_params_for_book(source)

    redirect_url = get_url_with_params(
        viewname=viewname,
        url_kwargs=url_kwargs,
        service_id=service_id,
        date=date_str,
    )

    errors = validate_params_for_book(service_id, date_str, time_str)
    if errors:
        return errors, data, redirect_url

    try:
        start_datetime = set_start_datetime(date_str, time_str)
    except ValueError:
       return ['Неверный формат даты или времени.'], data, redirect_url

    if start_datetime < timezone.now():
        return ['Нельзя записаться на прошедшее время.'], data, redirect_url

    master = get_object_or_404(Master, id=master_id, is_active=True, user__is_active=True)
    service = get_object_or_404(
        get_available_services(master, with_category=False), id=service_id
    )

    data = {
        'master': master,
        'service': service,
        'date': date_str,
        'time': time_str,
        'start_datetime': start_datetime,
    }
    return [], data, redirect_url
