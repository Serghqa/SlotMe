from django.apps import apps
from django.db import DatabaseError, IntegrityError
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from datetime import datetime, timedelta
from apps.core.decorators import master_required, guest_only
from apps.core.utils import get_paginated_page, get_url_with_params, get_next_url
from apps.core.choices import StatusChoices
from apps.services.utils import get_available_services
from .forms import GuestBookingForm
from .models import Appointment
from .services import get_params_for_book, validate_params_for_book, set_start_datetime, create_appointment


Master = apps.get_model('masters', 'Master')
ScheduleException = apps.get_model('masters', 'ScheduleException')


@login_required
def book_appointment_view(request, master_id):
    """
    Представление для записи на приём к мастеру.
    """
    url_kwargs = {'master_id': master_id}
    service_id, date_str, time_str = get_params_for_book(request.POST)

    redirect_url = get_url_with_params(
        viewname='masters:master_detail',
        url_kwargs=url_kwargs,
        service_id=service_id,
        date=date_str,
    )

    if request.method != 'POST':
        return redirect(redirect_url)

    if not request.user.is_client:
        messages.error(request, 'Только клиенты могут записываться на приём.')
        return redirect(redirect_url)

    errors = validate_params_for_book(service_id, date_str, time_str)
    if errors:
        for error in errors:
            messages.error(request, error)

        return redirect(redirect_url)

    # Собираем datetime
    try:
        start_datetime = set_start_datetime(date_str, time_str)
    except ValueError:
        messages.error(request, 'Неверный формат даты или времени.')
        return redirect(redirect_url)

    # Проверка: не в прошлом
    if start_datetime < timezone.now():
        messages.error(request, 'Нельзя записаться на прошедшее время.')
        return redirect(redirect_url)

    master = get_object_or_404(
        Master,
        id=master_id,
        is_active=True,
        user__is_active=True
    )
    service = get_object_or_404(
        get_available_services(master, with_category=False),
        id=service_id
    )

    try:
        _, error = create_appointment(
            client=request.user,
            master=master,
            service=service,
            start_datetime=start_datetime
        )

    except IntegrityError:
        error = 'Это время только что заняли. Попробуйте другое.'

    except DatabaseError:
        error = 'Ошибка базы данных. Попробуйте позже.'

    if error:
        messages.error(request, 'Неудалось записаться на услугу.')
        messages.error(request, error)
        return redirect(redirect_url)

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
    to_appointments_url = get_next_url(request, reverse('appointments:client_appointments'))

    if not appointment.can_be_cancelled:
        messages.error(request, 'Эту запись нельзя отменить.')
        return redirect(to_appointments_url)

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
        return redirect(to_appointments_url)


    context = {
        'appointment': appointment,
        'to_appointments_url': to_appointments_url,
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

    context = {
        'appointments': appointments,
        'selected_date': selected_date,
        'prev_date': prev_date,
        'next_date': next_date,
        'raw_date_str': date_str,
    }
    return render(request, 'appointments/master_schedule.html', context)


@guest_only
def guest_book_view(request, master_id):
    """Представление записи гостя."""

    url_kwargs = {'master_id': master_id}

    source = request.POST if request.method == 'POST' else request.GET
    service_id, date_str, time_str = get_params_for_book(source)

    to_master_detail_url = get_url_with_params(
        viewname='masters:master_detail',
        url_kwargs=url_kwargs,
        service_id=service_id,
        date=date_str,
    )

    errors = validate_params_for_book(service_id, date_str, time_str)

    if errors:
        for error in errors:
            messages.error(request, error)

        return redirect(to_master_detail_url)

    # Собираем datetime
    try:
        start_datetime = set_start_datetime(date_str, time_str)
    except ValueError:
        messages.error(request, 'Неверный формат даты или времени.')
        return redirect(to_master_detail_url)

    # Проверка: не в прошлом
    if start_datetime < timezone.now():
        messages.error(request, 'Нельзя записаться на прошедшее время.')
        return redirect(to_master_detail_url)

    master = get_object_or_404(Master, id=master_id, is_active=True, user__is_active=True)

    service = get_object_or_404(
        get_available_services(master, with_category=False),
        id=service_id
    )

    form = GuestBookingForm(request.POST) if request.method == 'POST' else GuestBookingForm()
    # Форма
    if request.method == 'POST':
        if form.is_valid():
            try:
                _, error = create_appointment(
                    master=master,
                    service=service,
                    start_datetime=start_datetime,
                    guest_name=form.cleaned_data['guest_name'],
                    guest_phone=form.cleaned_data['guest_phone'],
                )

            except IntegrityError:
                error = 'Это время только что заняли. Попробуйте другое.'

            except DatabaseError:
                error = 'Ошибка базы данных. Попробуйте позже.'

            if error:
                messages.error(request, 'Неудалось записаться на услугу.')
                messages.error(request, error)

                return redirect(to_master_detail_url)

            else:
                messages.success(
                    request,
                    f"Вы записаны к {master.user.name_display} "
                    f"на {start_datetime:%d.%m.%Y} в {start_datetime:%H:%M}. "
                )
                return redirect('home')

    context = {
        'master': master,
        'service': service,
        'date': date_str,
        'time': time_str,
        'start_datetime': start_datetime,
        'form': form,
        'to_master_detail_url': to_master_detail_url,
        'next_url': to_master_detail_url
    }
    return render(request, 'appointments/guest_booking.html', context)