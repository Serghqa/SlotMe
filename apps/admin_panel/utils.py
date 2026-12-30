import json

from datetime import datetime
from django.utils import timezone


def get_appointments_for_date(request, base_queryset):
    """
    Фильтрует base_queryset по дате из request.GET['date'] (default — сегодня)
    и возвращает (appointments_queryset, selected_date, appointment_dates_json).

    base_queryset — уже отфильтрованный по client/guest_phone.
    """
    selected_date = timezone.localdate()
    date_str = request.GET.get('date')

    if date_str:
        try:
            selected_date = datetime.fromisoformat(date_str).date()
        except ValueError:
            selected_date = timezone.localdate()
            date_str = selected_date.isoformat()

    appointments_queryset = base_queryset.filter(start_datetime__date=selected_date)

    dates_queryset = base_queryset.dates('start_datetime', 'day')
    appointment_dates_json = json.dumps([d.isoformat() for d in dates_queryset])

    return appointments_queryset, selected_date, appointment_dates_json
