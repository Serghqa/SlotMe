import json

from datetime import datetime, timedelta
from django.apps import apps
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django_ratelimit.decorators import ratelimit
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.decorators import master_required, guest_only
from apps.core.choices import StatusChoices
from apps.core.utils import get_paginated_page, get_next_url, get_return_url_and_label
from apps.masters.utils import get_working_dates
from .forms import GuestBookingForm
from .models import Appointment
from .services import create_appointment, prepare_booking_context


Master = apps.get_model('masters', 'Master')
ScheduleException = apps.get_model('masters', 'ScheduleException')


@login_required
@require_POST
def book_appointment_view(request, master_id):
    """
    Представление для записи на приём к мастеру.
    """
    errors, context, redirect_url = prepare_booking_context(request, master_id)
    if errors:
        for error in errors:
            messages.error(request, error)
        return redirect(redirect_url)

    if not request.user.is_client:
        messages.error(request, 'Только клиенты могут записываться на приём.')
        return redirect(redirect_url)

    master = context.get('master')
    service = context.get('service')
    start_datetime=context.get('start_datetime')

    _, error = create_appointment(
        client=request.user,
        master=master,
        service=service,
        start_datetime=start_datetime
    )

    if error:
        messages.error(request, 'Не удалось записаться на услугу.')
        messages.error(request, error)
        return redirect(redirect_url)

    else:
        messages.success(
            request,
            f"Вы записаны к {master.user.name_display} "
            f"на {start_datetime:%d.%m.%Y} в {start_datetime:%H:%M}."
        )
        return redirect('appointments:client_appointments')


@login_required
def client_appointments_view(request):
    """
    Представление для отображения записей клиента.
    """
    appointments_queryset = Appointment.objects.filter(
        client=request.user
    ).select_related('master__user', 'service').order_by('-start_datetime')

    # Определяем текущую вкладку (по умолчанию 'upcoming')
    tab = request.GET.get('tab', 'upcoming')
    if tab not in ('upcoming', 'past'):
        tab = 'upcoming'
    now = timezone.now()

    # Фильтруем данные в зависимости от выбранной вкладки
    if tab == 'past':
        appointments_queryset = appointments_queryset.exclude(
            status=StatusChoices.BOOKED,
            start_datetime__gte=now
        )
    else:
        appointments_queryset = appointments_queryset.filter(
            status=StatusChoices.BOOKED,
            start_datetime__gte=now
        )

    page = request.GET.get('page', 1)
    appointments_page = get_paginated_page(appointments_queryset, page, 10)

    context = {
        'appointments': appointments_page,
        'current_tab': tab
    }

    return render(request, 'appointments/client_appointments.html', context)


@login_required
def client_cancel_appointment_view(request, appointment_id):
    """
    Представление отмены записи клиентом.
    """
    appointment = get_object_or_404(
        Appointment,
        id=appointment_id,
        client=request.user,
    )
    return_url, return_url_label = get_return_url_and_label(
        request,
        default_url=reverse('appointments:client_appointments')
    )
    next_url = get_next_url(request, return_url)

    if not appointment.can_be_cancelled:
        messages.error(request, 'Эту запись нельзя отменить.')
        return redirect(next_url)

    if request.method == 'POST':
        reason = request.POST.get('reason', '').strip() or 'Отменено клиентом'
        appointment.status = StatusChoices.CANCELLED
        appointment.cancel_reason = reason[:500]
        appointment.cancelled_at = timezone.now()
        appointment.save()

        messages.success(
            request,
            f"Запись к мастеру {appointment.master.user.name_display} на "
            f"{appointment.start_datetime:%d.%m.%Y} в {appointment.start_datetime:%H:%M} успешно отменена."
        )
        return redirect(next_url)


    context = {
        'appointment': appointment,
        'return_url': return_url,
        'return_url_label': return_url_label
    }
    return render(request, 'appointments/cancel_confirm.html', context)


@master_required
def master_schedule_view(request):
    """
    Представление записей у мастера.
    """
    date_str = request.GET.get('date')
    selected_date = timezone.localdate()
    if date_str:
        try:
            selected_date = datetime.fromisoformat(date_str).date()
        except ValueError:
            selected_date = timezone.localdate()
            date_str = selected_date.isoformat()
    else:
        date_str = selected_date.isoformat()

    # --- РАСЧЕТ ДАННЫХ ДЛЯ КНОПОК ---
    prev_date = selected_date - timedelta(days=1)
    next_date = selected_date + timedelta(days=1)

    master = request.user.master_profile

    appointments_queryset = Appointment.objects.filter(
        master=master,
        start_datetime__date=selected_date,
    ).select_related('client', 'service').order_by('start_datetime')

    page = request.GET.get('page', 1)
    appointments = get_paginated_page(appointments_queryset, page, 10)

    # --- Рабочие дни мастера (регулярка + исключения) для подсветки ---
    today = timezone.localdate()
    working_dates = get_working_dates(
        master,
        start_date=today - timedelta(days=settings.WORKING_DAYS_LOOKBACK),
        days_ahead=settings.WORKING_DAYS_HORIZON + settings.WORKING_DAYS_LOOKBACK,
    )
    working_dates_json = json.dumps(working_dates)

    context = {
        'appointments': appointments,
        'selected_date': selected_date,
        'prev_date': prev_date,
        'next_date': next_date,
        'raw_date_str': date_str,
        'working_dates_json': working_dates_json,
    }
    return render(request, 'appointments/master_schedule.html', context)


@guest_only
@ratelimit(key='ip', rate='5/h', method='POST', block=True)
def guest_book_view(request, master_id):
    """Представление записи гостя."""
    errors, context, redirect_url = prepare_booking_context(request, master_id)
    if errors:
        for error in errors:
            messages.error(request, error)
        return redirect(redirect_url)

    form = GuestBookingForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        master = context.get('master')
        service = context.get('service')
        start_datetime = context.get('start_datetime')
        guest_name = form.cleaned_data.get('guest_name', '')
        guest_phone = form.cleaned_data.get('guest_phone', '')

        _, error = create_appointment(
            master=master,
            service=service,
            start_datetime=start_datetime,
            guest_name=guest_name,
            guest_phone=guest_phone,
        )
        if error:
            messages.error(request, 'Не удалось записаться на услугу.')
            messages.error(request, error)
            return redirect(redirect_url)

        else:
            messages.success(
                request,
                f"Вы записаны к {master.user.name_display} "
                f"на {start_datetime:%d.%m.%Y} в {start_datetime:%H:%M}."
            )
            return redirect('home')

    context['form'] = form
    context['submit_text'] = 'Записаться'
    context['form_action'] = reverse('appointments:guest_book', args=[master_id])
    context['redirect_url'] = redirect_url
    return render(request, 'appointments/guest_booking.html', context)


def ratelimited(request, exception=None):
    """Страница 429 — слишком много запросов."""
    User = get_user_model()
    admin_phones = list(
        User.objects.filter(is_staff=True, is_active=True)\
            .exclude(phone='')\
                .values_list('phone', flat=True)
    )
    return render(request, 'appointments/ratelimited.html', {'admin_phones': admin_phones}, status=429)
