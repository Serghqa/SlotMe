from django.apps import apps
from django.utils import timezone
from datetime import datetime, date, timedelta, time
from typing import List, Tuple
from .choices import StatusChoices


Appointment = apps.get_model('appointments', 'Appointment')
Master = apps.get_model('masters', 'Master')
WorkSchedule = apps.get_model('masters', 'WorkSchedule')
ScheduleException = apps.get_model('masters', 'ScheduleException')
Service = apps.get_model('services', 'Service')

SLOT_STEP = 30


def get_available_slots(master: Master, target_date: date, service: Service) -> tuple[str | None, List[time]]:
    """
    Возвращает список объектов datetime.time — доступное время начала услуги
    для конкретного мастера на конкретную дату.
    """
    # 1. Проверяем исключения на дату (отпуск, особый день)
    exception = ScheduleException.objects.filter(master=master, date=target_date).first()
    if exception:
        if not exception.is_working:
            return 'У мастера выходной в этот день.', []
        start_time = exception.start_time
        end_time = exception.end_time
    else:
        # 2. Обычное расписание по дню недели
        schedule = WorkSchedule.objects.filter(
            master=master,
            day_of_week=target_date.weekday(),
            is_working=True
        ).first()
        if not schedule:
            return 'В этот день у мастера выходной.', []
        start_time = schedule.start_time
        end_time = schedule.end_time

    if not start_time or not end_time:
        return 'Не выбрана дата или время.', []

    # 3. Получаем занятые интервалы
    busy_queryset = Appointment.objects.filter(
        master=master,
        start_datetime__date=target_date,
        status=StatusChoices.BOOKED,
        end_datetime__isnull=False,
    ).values_list('start_datetime', 'end_datetime')
    busy_slots_local = [
        (
            timezone.localtime(start), timezone.localtime(end)
        ) for start, end in busy_queryset
    ]

    # 4. Генерируем свободные слоты с шагом 30 минут
    slots = []
    start_local_datetime = timezone.make_aware(datetime.combine(target_date, start_time))
    end_local_datetime = timezone.make_aware(datetime.combine(target_date, end_time))
    now_local_datetime = timezone.localtime()
    if target_date == now_local_datetime.date() and start_local_datetime < now_local_datetime:
        delta = SLOT_STEP - (now_local_datetime.minute % SLOT_STEP) % SLOT_STEP
        if delta == 0 and (now_local_datetime.second > 0 or now_local_datetime.microsecond > 0):
            delta = SLOT_STEP
        start_local_datetime = (
            now_local_datetime + timedelta(minutes=delta)
        ).replace(second=0, microsecond=0)

    duration = service.duration  # timedelta из DurationField
    current = start_local_datetime
    step = timedelta(minutes=SLOT_STEP)

    while current + duration <= end_local_datetime:
        slot_end = current + duration
        if not _is_overlapping(current, slot_end, busy_slots_local):
            slots.append(current.time())
        current += step

    return None, slots


def _is_overlapping(
        start_local: datetime,
        end_local: datetime,
        busy_slots: List[Tuple[datetime, datetime]]) -> bool:
    """Проверяет, пересекается ли интервал с занятыми слотами."""
    for start_local_busy, end_local_busy in busy_slots:
        if start_local < end_local_busy and end_local > start_local_busy:
            return True
    return False
