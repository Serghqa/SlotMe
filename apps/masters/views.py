import json

from datetime import datetime, timedelta
from django.apps import apps
from django.conf import settings
from django.shortcuts import render, get_object_or_404
from django.utils import timezone
from django.urls import reverse

from apps.core.decorators import master_required
from apps.core.choices import WeekdaysChoices
from apps.core.utils import get_paginated_page, get_return_url_and_label
from apps.core.services import get_available_slots
from apps.services.utils import get_available_services
from .models import Master
from .utils import get_available_masters, get_working_dates


Service = apps.get_model('services', 'Service')

BOOKING_HORIZON_DAYS = settings.BOOKING_HORIZON_DAYS


def master_list_view(request):
    """
    Страница со списком всех мастеров.
    """
    masters_queryset = get_available_masters()

    page = request.GET.get('page', 1)
    masters_page = get_paginated_page(masters_queryset, page, 5)

    return render(request, 'masters/master_list.html', {'masters': masters_page})


def master_detail_view(request, master_id):
    """
    Страница для записи к мастеру с детальной информацией.
    """
    master = get_object_or_404(
        Master,
        id=master_id,
        is_active=True,
        user__is_active=True
    )

    services = get_available_services(master)
    date_str = request.GET.get('date')
    service_id = request.GET.get('service_id')

    slots = []
    selected_date = timezone.localdate()
    selected_service = None

    if date_str:
        try:
            selected_date = datetime.fromisoformat(date_str).date()
        except ValueError:
            selected_date = timezone.localdate()
            date_str = selected_date.isoformat()
    else:
        date_str = selected_date.isoformat()

    if service_id and service_id.isdigit():
        selected_service = get_object_or_404(services, id=service_id)

    today = timezone.localdate()
    if selected_service:
        if selected_date >= today:
            _, slots = get_available_slots(master, selected_date, selected_service)

    max_date = today + timedelta(days=BOOKING_HORIZON_DAYS)

    working_dates = get_working_dates(
        master,
        start_date=today,
        days_ahead=BOOKING_HORIZON_DAYS,
    )

    context = {
        'master': master,
        'services': services,
        'selected_date': selected_date,
        'selected_service': selected_service,
        'slots': slots,
        'today': today,
        'raw_date_str': date_str,
        'working_dates_json': json.dumps(working_dates),
        'booking_horizon_days': BOOKING_HORIZON_DAYS,
        'max_date': max_date,
    }
    return render(request, 'masters/master_detail.html', context)


def masters_by_service_view(request, service_id):
    """
    Представление списка всех мастеров, которые предоставляют конкретную услугу.
    """
    service = get_object_or_404(
        Service.objects.select_related('category'),
        id=service_id,
        is_active=True,
        category__is_active=True
    )
    masters_queryset = get_available_masters(service=service)

    page = request.GET.get('page', 1)
    masters_page = get_paginated_page(masters_queryset, page, 5)

    return_url, return_url_label = get_return_url_and_label(
        request=request,
        default_url=reverse('services:service_list'),
    )

    context = {
        'masters': masters_page,
        'selected_service': service,
        'return_url': return_url,
        'return_url_label': return_url_label
    }

    return render(request, 'masters/master_list.html', context)


@master_required
def master_schedule_view(request):
    """График текущего мастера."""
    master = request.user.master_profile

    schedule_by_day = {s.day_of_week: s for s in master.schedule.all()}
    schedules = []
    for day_code, day_label in WeekdaysChoices.choices:
        schedules.append({
            'day_label': day_label,
            'schedule': schedule_by_day.get(day_code)
        })

    exceptions_queryset = master.exceptions.order_by('-date')

    date_str = request.GET.get('date')
    type_filter = request.GET.get('type')
    if date_str:
        try:
            filter_date = datetime.fromisoformat(date_str).date()
            exceptions_queryset = exceptions_queryset.filter(date=filter_date)
        except ValueError:
            date_str = ''
    if type_filter == 'day_off':
        exceptions_queryset = exceptions_queryset.filter(is_working=False)
    elif type_filter == 'special_schedule':
        exceptions_queryset = exceptions_queryset.filter(is_working=True)

    # Все даты, на которые у мастера есть исключения (для подсветки в календаре)
    exception_dates = master.exceptions.values_list('date', flat=True).distinct()
    exception_dates_json = json.dumps([d.isoformat() for d in exception_dates])

    page = request.GET.get('page', 1)
    exceptions_page = get_paginated_page(exceptions_queryset, page, 5)

    context = {
        'master': master,
        'schedules': schedules,
        'exceptions': exceptions_page,
        'selected_date': date_str or '',
        'selected_type': type_filter or '',
        'exception_dates_json': exception_dates_json,
    }

    return render(request, 'masters/master_schedule.html', context)
