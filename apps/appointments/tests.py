import pytest

from datetime import datetime, time, timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.appointments.models import Appointment
from apps.appointments.services import (
    create_appointment,
    check_appointment_limit,
    get_params_for_book,
    validate_params_for_book,
    set_start_datetime,
    prepare_booking_context,
)
from apps.appointments.forms import GuestBookingForm
from apps.core.choices import StatusChoices

User = get_user_model()
pytestmark = pytest.mark.django_db


def _dt(date, hour, minute=0):
    """Aware datetime для даты + времени в локальной TZ."""
    naive = datetime.combine(date, time(hour, minute))
    return timezone.make_aware(naive, timezone.get_current_timezone())


# ============================================================
# 1. models.py — Appointment
# ============================================================

class TestAppointmentModel:
    """Тесты модели Appointment."""

    def test_str(self, master, master_schedule, service, client_user, next_monday):
        """__str__ содержит дату и время."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        s = str(appointment)
        assert 'Запись' in s
        assert '10:00' in s
        assert '11:00' in s

    def test_set_end_datetime(self, master, service, client_user, next_monday):
        """set_end_datetime вычисляет end_datetime."""
        appointment = Appointment(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        appointment.set_end_datetime()
        assert appointment.end_datetime == _dt(next_monday, 11, 0)

    def test_save_sets_end_datetime(self, master, service, client_user, next_monday):
        """save() автоматически устанавливает end_datetime."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        assert appointment.end_datetime == _dt(next_monday, 11, 0)

    def test_save_sets_cancelled_at(self, master, service, client_user, next_monday):
        """save() устанавливает cancelled_at при CANCELLED."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.CANCELLED,
        )
        assert appointment.cancelled_at is not None

    def test_client_name_display_client(self, master, service, client_user, next_monday):
        """client_name_display для клиента."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        assert appointment.client_name_display == client_user.name_display

    def test_client_name_display_guest(self, master, service, next_monday):
        """client_name_display для гостя."""
        appointment = Appointment.objects.create(
            client=None, guest_name='Гость', guest_phone='+79990000010',
            master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        assert appointment.client_name_display == 'Гость'

    def test_client_phone_display_client(self, master, service, client_user, next_monday):
        """client_phone_display для клиента."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        assert '999' in appointment.client_phone_display

    def test_client_phone_display_guest(self, master, service, next_monday):
        """client_phone_display для гостя."""
        appointment = Appointment.objects.create(
            client=None, guest_name='Гость', guest_phone='+79990000010',
            master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        assert '999' in appointment.client_phone_display

    def test_is_booked(self, master, service, client_user, next_monday):
        """is_booked = status == BOOKED."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        assert appointment.is_booked is True

    def test_is_cancelled(self, master, service, client_user, next_monday):
        """is_cancelled = status == CANCELLED."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.CANCELLED,
        )
        assert appointment.is_cancelled is True

    def test_is_past(self, master, service, client_user):
        """is_past = start_datetime < now."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(timezone.localdate() - timedelta(days=1), 10, 0),
            status=StatusChoices.BOOKED,
        )
        assert appointment.is_past is True

    def test_is_ongoing(self, master, service, client_user):
        """is_ongoing = BOOKED and start <= now < end."""
        now = timezone.now()
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=now - timedelta(minutes=10),
            status=StatusChoices.BOOKED,
        )
        assert appointment.is_ongoing is True

    def test_can_be_cancelled(self, master, service, client_user, next_monday):
        """can_be_cancelled = is_booked and not is_past."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        assert appointment.can_be_cancelled is True

    def test_allowed_transitions_booked_future(self, master, service, client_user, next_monday):
        """BOOKED + будущее → [BOOKED, CANCELLED]."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        assert StatusChoices.CANCELLED in appointment.allowed_status_transitions
        assert StatusChoices.COMPLETED not in appointment.allowed_status_transitions

    def test_allowed_transitions_cancelled(self, master, service, client_user, next_monday):
        """CANCELLED → [CANCELLED]."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.CANCELLED,
        )
        assert appointment.allowed_status_transitions == [StatusChoices.CANCELLED]

    def test_status_display(self, master, service, client_user, next_monday):
        """status_display для BOOKED."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        assert appointment.status_display == 'Забронирована'

    def test_constraint_client_xor_guest(self, master, service, next_monday):
        """CheckConstraint: client XOR guest → IntegrityError."""
        with pytest.raises(IntegrityError):
            Appointment.objects.create(
                client=None, guest_name='', guest_phone='',
                master=master, service=service,
                start_datetime=_dt(next_monday, 10, 0),
                status=StatusChoices.BOOKED,
            )

    def test_unique_active_booking(self, master, service, client_user, next_monday):
        """UniqueConstraint: активная запись уникальна (master, start)."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        with pytest.raises(IntegrityError):
            Appointment.objects.create(
                client=client_user, master=master, service=service,
                start_datetime=_dt(next_monday, 10, 0),
                status=StatusChoices.BOOKED,
            )

    def test_cancelled_not_unique(self, master, service, client_user, next_monday):
        """CANCELLED не участвует в unique → можно создать."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.CANCELLED,
        )
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        assert appointment.pk is not None


# ============================================================
# 2. services.py — check_appointment_limit
# ============================================================

class TestCheckAppointmentLimit:
    """Тесты check_appointment_limit."""

    def test_client_none_ok(self):
        """client=None → (True, '')."""
        can_book, error = check_appointment_limit(client=None)
        assert can_book is True
        assert error == ''

    @override_settings(MAX_ACTIVE_APPOINTMENTS=2)
    def test_client_under_limit(self, master, master_schedule, service, client_user, next_monday):
        """Клиент с 1 активной → можно."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        can_book, error = check_appointment_limit(client=client_user)
        assert can_book is True

    @override_settings(MAX_ACTIVE_APPOINTMENTS=2)
    def test_client_at_limit(self, master, master_schedule, service, client_user, next_monday):
        """Клиент с 2 активными → лимит."""
        for h in (10, 12):
            Appointment.objects.create(
                client=client_user, master=master, service=service,
                start_datetime=_dt(next_monday, h, 0),
                status=StatusChoices.BOOKED,
            )
        can_book, error = check_appointment_limit(client=client_user)
        assert can_book is False
        assert 'активных' in error.lower()

    def test_cancelled_not_counted(self, master, master_schedule, service, client_user, next_monday):
        """CANCELLED не считается."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.CANCELLED,
        )
        can_book, error = check_appointment_limit(client=client_user)
        assert can_book is True

    def test_past_not_counted(self, master, service, client_user):
        """Прошедшие BOOKED не считаются."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(timezone.localdate() - timedelta(days=1), 10, 0),
            status=StatusChoices.BOOKED,
        )
        can_book, error = check_appointment_limit(client=client_user)
        assert can_book is True


# ============================================================
# 3. services.py — create_appointment
# ============================================================

class TestCreateAppointment:
    """Тесты create_appointment."""

    def test_client_success(self, master, master_schedule, service, client_user, next_monday):
        """Клиент — успех."""
        appointment, error = create_appointment(
            master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            client=client_user,
        )
        assert error is None
        assert appointment is not None
        assert appointment.status == StatusChoices.BOOKED
        assert appointment.end_datetime == _dt(next_monday, 11, 0)

    def test_guest_success(self, master, master_schedule, service, next_monday):
        """Гость — успех."""
        appointment, error = create_appointment(
            master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            guest_name='Гость', guest_phone='+79990000010',
        )
        assert error is None
        assert appointment is not None
        assert appointment.client is None
        assert appointment.guest_phone

    def test_master_unavailable(self, master, master_schedule, service, client_user, next_monday):
        """Мастер недоступен → ошибка."""
        master.is_active = False
        master.save()
        appointment, error = create_appointment(
            master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            client=client_user,
        )
        assert appointment is None
        assert 'недоступен' in error.lower()

    def test_service_inactive(self, master, master_schedule, service, client_user, next_monday):
        """Услуга неактивна → ошибка."""
        service.is_active = False
        service.save()
        appointment, error = create_appointment(
            master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            client=client_user,
        )
        assert appointment is None
        assert 'недоступна' in error.lower()

    def test_master_does_not_provide_service(self, master, master_schedule, category, client_user, next_monday):
        """Мастер не оказывает услугу → ошибка."""
        from apps.services.models import Service
        other = Service.objects.create(
            name='Другая', price=500, duration=timedelta(minutes=30),
            is_active=True, category=category,
        )
        appointment, error = create_appointment(
            master=master, service=other,
            start_datetime=_dt(next_monday, 10, 0),
            client=client_user,
        )
        assert appointment is None
        assert 'не оказывает' in error.lower()

    def test_slot_busy(self, master, master_schedule, service, client_user, next_monday):
        """Слот занят → ошибка."""
        create_appointment(
            master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            client=client_user,
        )
        appointment, error = create_appointment(
            master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            client=client_user,
        )
        assert appointment is None
        assert error is not None

    def test_overlapping_slot(self, master, master_schedule, service, client_user, next_monday):
        """Пересечение → ошибка."""
        create_appointment(
            master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            client=client_user,
        )
        appointment, error = create_appointment(
            master=master, service=service,
            start_datetime=_dt(next_monday, 10, 30),
            client=client_user,
        )
        assert appointment is None
        assert error is not None

    def test_guest_no_limit(self, master, master_schedule, service, next_monday):
        """Гость не ограничен по активным."""
        for h in (10, 11, 12, 13, 14):
            appointment, error = create_appointment(
                master=master, service=service,
                start_datetime=_dt(next_monday, h, 0),
                guest_name='Гость', guest_phone='+79990000010',
            )
            assert error is None, f'hour {h}: {error}'

    def test_past_time(self, master, master_schedule, service, client_user):
        """Прошедшее время → ошибка."""
        past = timezone.now() - timedelta(hours=2)
        appointment, error = create_appointment(
            master=master, service=service,
            start_datetime=past,
            client=client_user,
        )
        assert appointment is None
        assert error is not None


# ============================================================
# 4. services.py — утилиты
# ============================================================

class TestGetParamsForBook:
    """Тесты get_params_for_book."""

    def test_all_params(self):
        """Все параметры из QueryDict."""
        from django.http import QueryDict
        qd = QueryDict('service_id=5&date=2026-12-22&time=10:00')
        service_id, date_str, time_str = get_params_for_book(qd)
        assert service_id == '5'
        assert date_str == '2026-12-22'
        assert time_str == '10:00'

    def test_empty(self):
        """Пустой QueryDict → (None, None, None)."""
        from django.http import QueryDict
        qd = QueryDict('')
        service_id, date_str, time_str = get_params_for_book(qd)
        assert service_id is None
        assert date_str is None
        assert time_str is None


class TestValidateParamsForBook:
    """Тесты validate_params_for_book."""

    def test_all_valid(self):
        """Все параметры валидны → пустой список."""
        errors = validate_params_for_book('5', '2026-12-22', '10:00')
        assert errors == []

    def test_missing_service(self):
        """Нет service_id → ошибка."""
        errors = validate_params_for_book(None, '2026-12-22', '10:00')
        assert len(errors) == 1

    def test_invalid_service(self):
        """service_id не число → ошибка."""
        errors = validate_params_for_book('abc', '2026-12-22', '10:00')
        assert len(errors) == 1

    def test_missing_date_time(self):
        """Нет date/time → ошибка."""
        errors = validate_params_for_book('5', None, None)
        assert len(errors) == 1


class TestSetStartDatetime:
    """Тесты set_start_datetime."""

    def test_valid(self):
        """Валидная дата/время → aware datetime."""
        dt = set_start_datetime('2026-12-22', '10:00')
        assert dt.year == 2026
        assert dt.month == 12
        assert dt.day == 22
        assert dt.hour == 10
        assert dt.tzinfo is not None

    def test_invalid(self):
        """Невалидный формат → ValueError."""
        with pytest.raises(ValueError):
            set_start_datetime('invalid', '10:00')


# ============================================================
# 5. forms.py — GuestBookingForm
# ============================================================

class TestGuestBookingForm:
    """Тесты GuestBookingForm."""

    def test_valid(self):
        """Валидные данные → форма валидна."""
        form = GuestBookingForm(data={
            'guest_name': 'Гость',
            'guest_phone': '+79990000010',
        })
        assert form.is_valid(), form.errors

    def test_missing_name(self):
        """Нет имени → ошибка."""
        form = GuestBookingForm(data={
            'guest_name': '',
            'guest_phone': '+79990000010',
        })
        assert not form.is_valid()
        assert 'guest_name' in form.errors

    def test_invalid_phone(self):
        """Невалидный телефон → ошибка."""
        form = GuestBookingForm(data={
            'guest_name': 'Гость',
            'guest_phone': 'not-a-phone',
        })
        assert not form.is_valid()
        assert 'guest_phone' in form.errors


# ============================================================
# 6. views.py
# ============================================================

class TestBookAppointmentView:
    """Тесты book_appointment_view."""

    def test_anonymous_redirect(self, client, master, service, next_monday):
        """Аноним → редирект на login."""
        response = client.post(
            reverse('appointments:book', args=[master.pk]),
            {'service_id': service.pk, 'date': next_monday.isoformat(), 'time': '10:00'},
        )
        assert response.status_code == 302
        assert 'login' in response.url

    def test_get_not_allowed(self, client, client_user, master, service):
        """GET → 405 (require_POST)."""
        client.force_login(client_user)
        response = client.get(reverse('appointments:book', args=[master.pk]))
        assert response.status_code == 405

    def test_client_success(self, client, client_user, master, master_schedule, service, next_monday):
        """Клиент — успех."""
        client.force_login(client_user)
        response = client.post(
            reverse('appointments:book', args=[master.pk]),
            {'service_id': service.pk, 'date': next_monday.isoformat(), 'time': '10:00'},
        )
        assert response.status_code == 302
        assert Appointment.objects.filter(client=client_user).count() == 1

    def test_master_cannot_book(self, client, master, service, next_monday):
        """Мастер не может записаться → ошибка."""
        client.force_login(master.user)
        response = client.post(
            reverse('appointments:book', args=[master.pk]),
            {'service_id': service.pk, 'date': next_monday.isoformat(), 'time': '10:00'},
        )
        assert response.status_code == 302
        assert Appointment.objects.count() == 0


class TestClientAppointmentsView:
    """Тесты client_appointments_view."""

    def test_anonymous_redirect(self, client):
        """Аноним → редирект на login."""
        response = client.get(reverse('appointments:client_appointments'))
        assert response.status_code == 302

    def test_upcoming(self, client, client_user, master, master_schedule, service, next_monday):
        """Вкладка upcoming — будущие BOOKED."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        client.force_login(client_user)
        response = client.get(reverse('appointments:client_appointments'))
        assert response.status_code == 200
        assert len(response.context['appointments']) == 1

    def test_past(self, client, client_user, master, service):
        """Вкладка past — прошедшие."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(timezone.localdate() - timedelta(days=1), 10, 0),
            status=StatusChoices.BOOKED,
        )
        client.force_login(client_user)
        response = client.get(reverse('appointments:client_appointments') + '?tab=past')
        assert response.status_code == 200
        assert len(response.context['appointments']) == 1


class TestClientCancelAppointmentView:
    """Тесты client_cancel_appointment_view."""

    def test_get_confirm(self, client, client_user, master, master_schedule, service, next_monday):
        """GET → страница подтверждения."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        client.force_login(client_user)
        response = client.get(reverse('appointments:client_cancel', args=[appointment.pk]))
        assert response.status_code == 200

    def test_post_cancel(self, client, client_user, master, master_schedule, service, next_monday):
        """POST → отмена."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        client.force_login(client_user)
        response = client.post(reverse('appointments:client_cancel', args=[appointment.pk]))
        assert response.status_code == 302
        appointment.refresh_from_db()
        assert appointment.status == StatusChoices.CANCELLED

    def test_cancel_past_not_allowed(self, client, client_user, master, service):
        """Прошедшую запись нельзя отменить."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(timezone.localdate() - timedelta(days=1), 10, 0),
            status=StatusChoices.BOOKED,
        )
        client.force_login(client_user)
        response = client.post(reverse('appointments:client_cancel', args=[appointment.pk]))
        assert response.status_code == 302
        appointment.refresh_from_db()
        assert appointment.status == StatusChoices.BOOKED


class TestMasterScheduleView:
    """Тесты master_schedule_view."""

    def test_anonymous_redirect(self, client):
        """Аноним → редирект на login."""
        response = client.get(reverse('appointments:master_schedule'))
        assert response.status_code == 302

    def test_master_get(self, client, master, master_schedule, service, client_user, next_monday):
        """Мастер → 200, записи на дату."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 10, 0),
            status=StatusChoices.BOOKED,
        )
        client.force_login(master.user)
        response = client.get(reverse('appointments:master_schedule') + f'?date={next_monday.isoformat()}')
        assert response.status_code == 200
        assert len(response.context['appointments']) == 1

    def test_client_denied(self, client, client_user):
        """Клиент → 403."""
        client.force_login(client_user)
        response = client.get(reverse('appointments:master_schedule'))
        assert response.status_code == 403


class TestGuestBookView:
    """Тесты guest_book_view."""

    def test_get(self, client, master, service, next_monday):
        """GET → 200, форма."""
        response = client.get(
            reverse('appointments:guest_book', args=[master.pk])
            + f'?service_id={service.pk}&date={next_monday.isoformat()}&time=10:00'
        )
        assert response.status_code == 200

    def test_post_success(self, client, master, master_schedule, service, next_monday):
        """POST → гостевая запись создана."""
        response = client.post(
            reverse('appointments:guest_book', args=[master.pk]),
            {
                'service_id': service.pk,
                'date': next_monday.isoformat(),
                'time': '10:00',
                'guest_name': 'Гость',
                'guest_phone': '+79990000010'
            },
        )
        assert response.status_code == 302
        assert Appointment.objects.filter(guest_phone='+79990000010').count() == 1
