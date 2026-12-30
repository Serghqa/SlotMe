import json

from datetime import datetime
from django.apps import apps
from django.db import DatabaseError, IntegrityError
from django.db.models import ProtectedError, Q
from django.contrib import messages
from django.contrib.auth import get_user_model
from apps.core.decorators import admin_required
from django.shortcuts import redirect, render, get_object_or_404
from django.views.decorators.http import require_POST
from django.urls import reverse
from django.utils import timezone

from apps.appointments.services import prepare_booking_context, create_appointment
from apps.appointments.forms import GuestBookingForm
from apps.core.choices import StatusChoices, WeekdaysChoices
from apps.core.utils import get_paginated_page, get_next_url, get_url_with_params, get_return_url_and_label, get_return_url
from apps.masters.forms import ScheduleExceptionForm
from apps.services.utils import get_available_services, filter_by_category_slug
from .utils import get_appointments_for_date


Appointment = apps.get_model('appointments', 'Appointment')
Master = apps.get_model('masters', 'Master')
ScheduleException = apps.get_model('masters', 'ScheduleException')
User = get_user_model()


@admin_required
def master_list_view(request):
    """
    Страница со списком всех мастеров для администратора.
    Показывает активных мастеров, с пагинацией.
    """
    masters_queryset = Master.objects\
        .filter(is_active=True, user__is_active=True)\
            .order_by('user__first_name')

    page = request.GET.get('page', 1)
    masters_page = get_paginated_page(masters_queryset, page, 5)

    return render(request, 'admin_panel/master_list.html', {'masters': masters_page})


@admin_required
def services_by_master_view(request, master_id):
    """
    Страница со списком всех услуг мастера для администратора.
    """
    master = get_object_or_404(
        Master,
        id=master_id,
        is_active=True,
        user__is_active=True
    )

    category_slug = request.GET.get('category')

    services_queryset = get_available_services(master)
    services_queryset, categories, selected_category = \
        filter_by_category_slug(services_queryset, category_slug)

    page = request.GET.get('page', 1)
    services_page = get_paginated_page(services_queryset, page, 5)

    return_url, return_url_label = get_return_url_and_label(
        request=request,
        default_url=reverse('admin_panel:master_list')
    )

    context = {
        'master': master,
        'services': services_page,
        'categories': categories,
        'selected_category': selected_category,
        'return_url': return_url,
        'return_url_label': return_url_label
    }
    return render(request, 'admin_panel/master_services.html', context)


@admin_required
@require_POST
def update_appointment_status_view(request, appointment_id):
    """
    Обновление статуса записи.
    """
    appointment = get_object_or_404(
        Appointment,
        id=appointment_id,
    )

    next_url = get_next_url(request, reverse('admin_panel:appointment_list'))

    if not appointment.can_be_closed:
        if appointment.is_cancelled:
            messages.error(request, 'Запись отменена, изменить статус нельзя.')
        else:
            messages.error(request, 'Статус будущей записи менять запрещено.')

        return redirect(next_url)

    new_status = request.POST.get('status')
    if new_status not in appointment.allowed_status_transitions:
        messages.error(request, 'Нельзя изменить статус на этот.')
        return redirect(next_url)

    appointment.status = new_status
    try:
        appointment.save()
    except IntegrityError:
        messages.error(request, f"Не удалось обновить статус записи #{appointment.id}. Попробуйте ещё раз.")
        return redirect(next_url)
    except DatabaseError:
        messages.error(request, 'Ошибка базы данных. Попробуйте позже.')
        return redirect(next_url)

    if appointment.is_completed:
        messages.success(request, f"Запись #{appointment.id} отмечена как завершённая.")
    elif appointment.is_no_show:
        messages.warning(request, f"Запись #{appointment.id} отмечена как неявка.")

    return redirect(next_url)


@admin_required
def appointment_list_view(request):
    """Отображение всех записей для администратора."""
    date_str = request.GET.get('date')
    master_id = request.GET.get('master_id')
    status = request.GET.get('status')
    q = request.GET.get('q', '').strip()

    valid_statuses = [s[0] for s in StatusChoices.choices]

    now = timezone.localtime()

    appointments_queryset = Appointment.objects.select_related(
        'client', 'master__user', 'service'
    ).order_by('-start_datetime')

    if date_str:
        try:
            filter_date = datetime.fromisoformat(date_str).date()
            appointments_queryset = appointments_queryset.filter(start_datetime__date=filter_date)
        except ValueError:
            date_str = ''

    if master_id and master_id.isdigit():
        appointments_queryset = appointments_queryset.filter(master_id=master_id)

    if status in valid_statuses:
        appointments_queryset = appointments_queryset.filter(status=status)
    else:
        status = ''

    # --- Поиск по телефону/email/имени ---
    if q:
        appointments_queryset = appointments_queryset.filter(
            Q(client__email__icontains=q)
            | Q(client__phone__icontains=q)
            | Q(client__first_name__icontains=q)
            | Q(guest_phone__icontains=q)
            | Q(guest_name__icontains=q)
            | Q(master__user__email__icontains=q)
            | Q(master__user__phone__icontains=q)
            | Q(master__user__first_name__icontains=q)
        )

    page = request.GET.get('page', 1)
    appointments_page = get_paginated_page(appointments_queryset, page, 10)

    # Список мастеров для фильтра
    masters = Master.objects.filter(is_active=True, user__is_active=True).order_by('user__first_name')

    context = {
        'appointments': appointments_page,
        'masters': masters,
        'selected_date': date_str or '',
        'selected_master_id': master_id or '',
        'selected_status': status or '',
        'search_query': q,
        'status_choices': StatusChoices.choices,
        'now': now,
    }
    return render(request, 'admin_panel/appointment_list.html', context)


@admin_required
def cancel_appointment_view(request, appointment_id):
    """Представление отмены записи администратором."""
    appointment = get_object_or_404(
        Appointment.objects.select_related('master__user'),
        id=appointment_id,
    )

    return_url, return_url_label = get_return_url_and_label(
        request,
        reverse('admin_panel:appointment_list')
    )
    next_url = get_next_url(request, return_url)

    if request.method == 'POST':
        if not appointment.can_be_cancelled:
            if appointment.is_cancelled:
                messages.error(request, 'Запись уже отменена.')
            elif appointment.is_past:
                messages.error(request, 'Нельзя отменить прошедшую или уже начавшуюся запись.')
            else:
                messages.error(request, 'Эту запись нельзя отменить.')
            return redirect(next_url)

        reason = request.POST.get('reason', '').strip() or 'Отменено администратором'
        appointment.status = StatusChoices.CANCELLED
        appointment.cancel_reason = reason[:500]
        try:
            appointment.save()
        except IntegrityError:
            messages.error(request, 'Не удалось отменить запись. Попробуйте ещё раз.')
            return redirect(next_url)
        except DatabaseError:
            messages.error(request, 'Ошибка базы данных. Попробуйте позже.')
            return redirect(next_url)

        messages.success(
            request,
            f"Запись к мастеру {appointment.master.user.name_display} на "
            f"{appointment.start_datetime:%d.%m.%Y} в {appointment.start_datetime:%H:%M} успешно отменена."
        )

        return redirect(next_url)

    else:
        context = {
            'appointment': appointment,
            'return_url': return_url,
            'return_url_label': return_url_label
        }
        return render(request, 'appointments/cancel_confirm.html', context)


@admin_required
def master_schedule_view(request, master_id):
    """
    Страница с расписанием мастера для администратора.
    """
    master = get_object_or_404(
        Master,
        id=master_id,
        is_active=True,
        user__is_active=True
    )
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

    exception_dates = master.exceptions.values_list('date', flat=True).distinct()
    exception_dates_json = json.dumps([d.isoformat() for d in exception_dates])

    page = request.GET.get('page', 1)
    exceptions_page = get_paginated_page(exceptions_queryset, page, 10)

    return_url, return_url_label = get_return_url_and_label(
        request=request,
        default_url=reverse('admin_panel:master_list')
    )

    context = {
        'master': master,
        'schedules': schedules,
        'exceptions': exceptions_page,
        'return_url': return_url,
        'return_url_label': return_url_label,
        'selected_date': date_str or '',
        'selected_type': type_filter or '',
        'exception_dates_json': exception_dates_json,
    }
    return render(request, 'admin_panel/master_schedule.html', context)


@admin_required
def create_schedule_exception_view(request, master_id):
    """
    Создание исключения в расписании мастера для администратора.
    """
    master = get_object_or_404(
        Master, id=master_id, is_active=True, user__is_active=True
    )
    return_url, return_url_label = get_return_url_and_label(
        request,
        reverse('admin_panel:master_schedule', args=[master_id])
    )
    next_url = get_next_url(request, return_url)

    if request.method == 'POST':
        form = ScheduleExceptionForm(request.POST, master=master)
        if form.is_valid():
            form.save()
            messages.success(request, 'Исключение добавлено.')
            return redirect(next_url)
    else:
        form = ScheduleExceptionForm(master=master)

    # Даты, на которые у мастера уже есть исключения (для подсветки)
    exception_dates_json = json.dumps([
        d.isoformat() for d in master.exceptions.values_list('date', flat=True).distinct()
    ])

    context = {
        'master': master,
        'form': form,
        'return_url': return_url,
        'return_url_label': return_url_label,
        'exception_dates_json': exception_dates_json,
    }
    return render(request, 'admin_panel/schedule_exception_form.html', context)


@admin_required
def delete_schedule_exception_view(request, master_id, exception_id):
    """Удаление исключения в расписании мастера."""
    master = get_object_or_404(
        Master, id=master_id, is_active=True, user__is_active=True
    )
    exception = get_object_or_404(
        ScheduleException, id=exception_id, master=master
    )

    return_url, return_url_label = get_return_url_and_label(
        request,
        reverse('admin_panel:master_schedule', args=[master.id])
    )
    next_url = get_next_url(request, return_url)

    if request.method == 'POST':
        try:
            exception.delete()
            messages.success(request, 'Исключение удалено.')
        except ProtectedError as e:
            messages.error(request, str(e.args[0]))
        return redirect(next_url)

    context = {
        'master': master,
        'exception': exception,
        'return_url': return_url,
        'return_url_label': return_url_label
    }
    return render(request, 'admin_panel/schedule_exception_delete.html', context)


@admin_required
def admin_guest_book_view(request, master_id):
    """Представление записи клиента администратором."""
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
                f"Клиент записан к {master.user.name_display} "
                f"на {start_datetime:%d.%m.%Y} в {start_datetime:%H:%M}."
            )

            return redirect(
                get_url_with_params(
                    viewname='admin_panel:appointment_list',
                    master_id=master_id,
                    date=start_datetime.date().isoformat()
                )
            )

    context['form'] = form
    context['submit_text'] = 'Записать'
    context['form_action'] = reverse('admin_panel:guest_book', args=[master_id])
    context['redirect_url'] = redirect_url
    return render(request, 'appointments/guest_booking.html', context)


@admin_required
def admin_user_detail_view(request, user_id):
    """Страница информации о зарегистрированном пользователе для администратора."""
    user_obj = get_object_or_404(User, id=user_id)

    return_url, return_url_label = get_return_url_and_label(
        request,
        reverse('admin_panel:appointment_list')
    )

    client_appointments = None
    appointment_dates_json = '[]'
    selected_date = timezone.localdate()

    if user_obj.is_client:
        base_queryset = Appointment.objects.filter(client=user_obj).select_related('master__user', 'service')
        client_appointments, selected_date, appointment_dates_json = get_appointments_for_date(request, base_queryset)
        client_appointments = client_appointments.order_by('-start_datetime')

    context = {
        'user_obj': user_obj,
        'client_appointments': client_appointments,
        'selected_date': selected_date,
        'appointment_dates_json': appointment_dates_json,
        'return_url': return_url,
        'return_url_label': return_url_label
    }
    return render(request, 'admin_panel/user_detail.html', context)


@admin_required
def admin_guest_detail_view(request, appointment_id):
    """Страница информации о госте."""
    appointment = get_object_or_404(Appointment, id=appointment_id)

    return_url, return_url_label = get_return_url_and_label(
        request,
        reverse('admin_panel:appointment_list')
    )

    if appointment.client:
        # Это не гость — редирект на user_detail
        return redirect(
            get_url_with_params(
                viewname='admin_panel:user_detail',
                url_kwargs={'user_id': appointment.client.id},
                return_url=return_url,
            )
        )

    base_queryset = Appointment.objects.filter(guest_phone=appointment.guest_phone).select_related('master__user', 'service')
    guest_appointments, selected_date, appointment_dates_json = get_appointments_for_date(request, base_queryset)
    guest_appointments = guest_appointments.order_by('-start_datetime')

    context = {
        'guest_name': appointment.guest_name,
        'guest_phone': appointment.guest_phone,
        'user_obj': None,
        'guest_appointments': guest_appointments,
        'selected_date': selected_date,
        'appointment_dates_json': appointment_dates_json,
        'return_url': return_url,
        'return_url_label': return_url_label
    }
    return render(request, 'admin_panel/user_detail.html', context)
