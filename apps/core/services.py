from django.apps import apps
from django.utils import timezone
from datetime import datetime, date, timedelta
from .choices import StatusChoices


Appointment = apps.get_model('appointments', 'Appointment')
Master = apps.get_model('masters', 'Master')
WorkSchedule = apps.get_model('masters', 'WorkSchedule')
ScheduleException = apps.get_model('masters', 'ScheduleException')
Service = apps.get_model('services', 'Service')

SLOT_STEP = 30


def get_available_slots(master: Master, date: date, service: Service):
    """
    Возвращает список объектов datetime.time — доступное время начала услуги
    для конкретного мастера на конкретную дату.
    """
    # 1. Проверяем исключения на дату (отпуск, особый день)
    exception = ScheduleException.objects.filter(master=master, date=date).first()
    if exception:
        if not exception.is_working:
            return []
        start_time = exception.start_time
        end_time = exception.end_time
    else:
        # 2. Обычное расписание по дню недели
        schedule = WorkSchedule.objects.filter(
            master=master,
            day_of_week=date.weekday(),
            is_working=True
        ).first()
        if not schedule:
            return []
        start_time = schedule.start_time
        end_time = schedule.end_time

    if not start_time or not end_time:
        return []

    # 3. Получаем занятые интервалы
    busy_queryset = Appointment.objects.filter(
        master=master,
        start_datetime__date=date,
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
    start_local_datetime = timezone.make_aware(datetime.combine(date, start_time))
    end_local_datetime = timezone.make_aware(datetime.combine(date, end_time))
    now_local_datetime = timezone.localtime()
    if date == now_local_datetime.date():
        if start_local_datetime < now_local_datetime:
            minutes_to_add = SLOT_STEP - (now_local_datetime.minute % SLOT_STEP)
            start_local_datetime = now_local_datetime + timedelta(minutes=minutes_to_add) - \
                timedelta(seconds=now_local_datetime.second, microseconds=now_local_datetime.microsecond)

    duration = service.duration  # timedelta из DurationField
    current = start_local_datetime
    step = timedelta(minutes=SLOT_STEP)

    while current + duration <= end_local_datetime:
        slot_end = current + duration
        if not _is_overlapping(current, slot_end, busy_slots_local):
            slots.append(current.time())
        current += step

    return slots


def _is_overlapping(start_local: datetime, end_local: datetime, busy_slots):
    """Проверяет, пересекается ли интервал с занятыми слотами."""
    for start_local_busy, end_local_busy in busy_slots:
        if start_local < end_local_busy and end_local > start_local_busy:
            return True
    return False
