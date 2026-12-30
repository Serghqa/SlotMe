import pytest

from datetime import datetime, time, timedelta
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.http import QueryDict, Http404
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.appointments.models import Appointment
from apps.appointments.forms import GuestBookingForm
from apps.appointments.services import (
    create_appointment,
    check_appointment_limit,
    get_params_for_book,
    validate_params_for_book,
    prepare_booking_context,
    set_start_datetime,
)
from apps.appointments.views import ratelimited
from apps.core.choices import StatusChoices
from apps.masters.models import ScheduleException
from apps.services.models import Service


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

    def test_str(self, master, master_schedule, service, client_user, next_monday_datetime):
        """__str__ содержит дату и время."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        s = str(appointment)
        assert 'Запись' in s
        assert '10:00' in s
        assert '11:00' in s

    def test_set_end_datetime(self, master, service, client_user, next_monday_datetime):
        """set_end_datetime вычисляет end_datetime."""
        appointment = Appointment(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        appointment.set_end_datetime()
        assert appointment.end_datetime == _dt(next_monday_datetime.date(), 11, 0)

    def test_save_sets_end_datetime(self, master, service, client_user, next_monday_datetime):
        """save() автоматически устанавливает end_datetime."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        assert appointment.end_datetime == _dt(next_monday_datetime.date(), 11, 0)

    def test_save_sets_cancelled_at(self, master, service, client_user, next_monday_datetime):
        """save() устанавливает cancelled_at при CANCELLED."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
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

    def test_client_name_display_guest(self, master, service, guest_data, next_monday_datetime):
        """client_name_display для гостя."""
        appointment = Appointment.objects.create(
            client=None, guest_name=guest_data.name, guest_phone=guest_data.phone,
            master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        assert appointment.client_name_display == 'Гость'

    def test_client_phone_display_client(self, master, service, client_user, next_monday_datetime):
        """client_phone_display для клиента."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        assert '999' in appointment.client_phone_display

    def test_client_phone_display_guest(self, master, service, guest_data, next_monday_datetime):
        """client_phone_display для гостя."""
        appointment = Appointment.objects.create(
            client=None, guest_name=guest_data.name, guest_phone=guest_data.phone,
            master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        assert '999' in appointment.client_phone_display

    def test_is_booked(self, master, service, client_user, next_monday_datetime):
        """is_booked = status == BOOKED."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        assert appointment.is_booked is True

    def test_is_cancelled(self, master, service, client_user, next_monday_datetime):
        """is_cancelled = status == CANCELLED."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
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

    def test_can_be_cancelled(self, master, service, client_user, next_monday_datetime):
        """can_be_cancelled = is_booked and not is_past."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        assert appointment.can_be_cancelled is True

    def test_allowed_transitions_booked_future(self, master, service, client_user, next_monday_datetime):
        """BOOKED + будущее → [BOOKED, CANCELLED]."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        assert StatusChoices.CANCELLED in appointment.allowed_status_transitions
        assert StatusChoices.COMPLETED not in appointment.allowed_status_transitions

    def test_allowed_transitions_cancelled(self, master, service, client_user, next_monday_datetime):
        """CANCELLED → [CANCELLED]."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.CANCELLED,
        )
        assert appointment.allowed_status_transitions == [StatusChoices.CANCELLED]

    def test_status_display(self, master, service, client_user, next_monday_datetime):
        """status_display для BOOKED."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        assert appointment.status_display == 'Забронирована'

    def test_constraint_client_xor_guest(self, master, service, next_monday_datetime):
        """CheckConstraint: client XOR guest → IntegrityError."""
        with pytest.raises(IntegrityError):
            Appointment.objects.create(
                client=None, guest_name='', guest_phone='',
                master=master, service=service,
                start_datetime=next_monday_datetime,
                status=StatusChoices.BOOKED,
            )

    def test_unique_active_booking(self, master, service, client_user, next_monday_datetime):
        """UniqueConstraint: активная запись уникальна (master, start)."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        with pytest.raises(IntegrityError):
            Appointment.objects.create(
                client=client_user, master=master, service=service,
                start_datetime=next_monday_datetime,
                status=StatusChoices.BOOKED,
            )

    def test_cancelled_not_unique(self, master, service, client_user, next_monday_datetime):
        """CANCELLED не участвует в unique → можно создать."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.CANCELLED,
        )
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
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
    def test_client_under_limit(self, master, master_schedule, service, client_user, next_monday_datetime):
        """Клиент с 1 активной → можно."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        can_book, error = check_appointment_limit(client=client_user)
        assert can_book is True

    @override_settings(MAX_ACTIVE_APPOINTMENTS=2)
    def test_client_at_limit(self, master, master_schedule, service, client_user, next_monday_datetime):
        """Клиент с 2 активными → лимит."""
        for h in (0, 2):
            Appointment.objects.create(
                client=client_user, master=master, service=service,
                start_datetime=next_monday_datetime + timedelta(hours=h),
                status=StatusChoices.BOOKED,
            )
        can_book, error = check_appointment_limit(client=client_user)
        assert can_book is False
        assert 'активных' in error.lower()

    @override_settings(MAX_ACTIVE_APPOINTMENTS=1)
    def test_cancelled_not_counted(self, master, master_schedule, service, client_user, next_monday_datetime):
        """CANCELLED не считается."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.CANCELLED,
        )
        can_book, error = check_appointment_limit(client=client_user)
        assert can_book is True

    @override_settings(MAX_ACTIVE_APPOINTMENTS=1)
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

    def test_client_success(self, master, master_schedule, service, client_user, next_monday_datetime):
        """Клиент — успех."""
        appointment, error = create_appointment(
            master=master, service=service,
            start_datetime=next_monday_datetime,
            client=client_user,
        )
        assert error is None
        assert appointment is not None
        assert appointment.status == StatusChoices.BOOKED
        assert appointment.end_datetime == _dt(next_monday_datetime.date(), 11, 0)

    def test_guest_success(self, master, master_schedule, service, guest_data, next_monday_datetime):
        """Гость — успех."""
        appointment, error = create_appointment(
            master=master, service=service,
            start_datetime=next_monday_datetime,
            guest_name=guest_data.name, guest_phone=guest_data.phone,
        )
        assert error is None
        assert appointment is not None
        assert appointment.client is None
        assert appointment.guest_phone

    def test_master_unavailable(self, master, master_schedule, service, client_user, next_monday_datetime):
        """Мастер недоступен → ошибка."""
        master.is_active = False
        master.save()
        appointment, error = create_appointment(
            master=master, service=service,
            start_datetime=next_monday_datetime,
            client=client_user,
        )
        assert appointment is None
        assert 'недоступен' in error.lower()

    def test_service_inactive(self, master, master_schedule, service, client_user, next_monday_datetime):
        """Услуга неактивна → ошибка."""
        service.is_active = False
        service.save()
        appointment, error = create_appointment(
            master=master, service=service,
            start_datetime=next_monday_datetime,
            client=client_user,
        )
        assert appointment is None
        assert 'недоступна' in error.lower()

    def test_master_does_not_provide_service(self, master, master_schedule, category, client_user, next_monday_datetime):
        """Мастер не оказывает услугу → ошибка."""
        other = Service.objects.create(
            name='Другая', price=500, duration=timedelta(minutes=30),
            is_active=True, category=category,
        )
        appointment, error = create_appointment(
            master=master, service=other,
            start_datetime=next_monday_datetime,
            client=client_user,
        )
        assert appointment is None
        assert 'не оказывает' in error.lower()

    def test_slot_busy(self, master, master_schedule, service, client_user, next_monday_datetime):
        """Слот занят → ошибка."""
        create_appointment(
            master=master, service=service,
            start_datetime=next_monday_datetime,
            client=client_user,
        )
        appointment, error = create_appointment(
            master=master, service=service,
            start_datetime=next_monday_datetime,
            client=client_user,
        )
        assert appointment is None
        assert error is not None

    def test_overlapping_slot(self, master, master_schedule, service, client_user, next_monday_datetime):
        """Пересечение → ошибка."""
        create_appointment(
            master=master, service=service,
            start_datetime=next_monday_datetime,
            client=client_user,
        )
        appointment, error = create_appointment(
            master=master, service=service,
            start_datetime=next_monday_datetime + timedelta(minutes=30),
            client=client_user,
        )
        assert appointment is None
        assert error is not None

    override_settings(MAX_ACTIVE_APPOINTMENTS=1)
    def test_guest_no_limit(self, master, master_schedule, service, guest_data, next_monday_datetime):
        """Гость не ограничен по активным."""
        for h in (0, 2):
            appointment, error = create_appointment(
                master=master, service=service,
                start_datetime=next_monday_datetime + timedelta(hours=h),
                guest_name=guest_data.name, guest_phone=guest_data.phone,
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
        querydict = QueryDict('service_id=5&date=2026-12-22&time=10:00')
        service_id, date_str, time_str = get_params_for_book(querydict)
        assert service_id == '5'
        assert date_str == '2026-12-22'
        assert time_str == '10:00'

    def test_empty(self):
        """Пустой QueryDict → (None, None, None)."""
        querydict = QueryDict('')
        service_id, date_str, time_str = get_params_for_book(querydict)
        assert service_id is None
        assert date_str is None
        assert time_str is None


class TestValidateParamsForBook:
    """Тесты validate_params_for_book."""

    def test_all_valid(self):
        """Все параметры валидны → пустой список."""
        assert validate_params_for_book('5', '2026-12-22', '10:00') == []

    def test_missing_service(self):
        """Нет service_id → ошибка."""
        assert len(validate_params_for_book(None, '2026-12-22', '10:00')) == 1

    def test_invalid_service(self):
        """service_id не число → ошибка."""
        assert len(validate_params_for_book('abc', '2026-12-22', '10:00')) == 1

    def test_missing_date_time(self):
        """Нет date/time → ошибка."""
        assert len(validate_params_for_book('5', None, None)) == 1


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

    def test_valid(self, guest_data):
        """Валидные данные → форма валидна."""
        form = GuestBookingForm(data={
            'guest_name': guest_data.name,
            'guest_phone': guest_data.phone,
        })
        assert form.is_valid(), form.errors

    def test_missing_name(self, guest_data):
        """Нет имени → ошибка."""
        form = GuestBookingForm(data={
            'guest_name': '',
            'guest_phone': guest_data.phone,
        })
        assert not form.is_valid()
        assert 'guest_name' in form.errors

    def test_invalid_phone(self, guest_data):
        """Невалидный телефон → ошибка."""
        form = GuestBookingForm(data={
            'guest_name': guest_data.name,
            'guest_phone': 'not-a-phone',
        })
        assert not form.is_valid()
        assert 'guest_phone' in form.errors


# ============================================================
# 6. views.py
# ============================================================

class TestBookAppointmentView:
    """Тесты book_appointment_view."""

    def _get_url(self, args: list | None = None):
        return reverse('appointments:book', args=args)

    def test_anonymous_redirect(self, client, master, service, next_monday):
        """Аноним → редирект на login."""
        response = client.post(
            self._get_url(args=[master.pk]),
            {'service_id': service.pk, 'date': next_monday.isoformat(), 'time': '10:00'},
        )
        assert response.status_code == 302
        assert reverse('users:login') in response.url

    def test_get_not_allowed(self, client, client_user, master, service):
        """GET → 405 (require_POST)."""
        client.force_login(client_user)
        response = client.get(self._get_url(args=[master.pk]))
        assert response.status_code == 405

    def test_client_success(self, client, client_user, master, master_schedule, service, next_monday):
        """Клиент — успех."""
        client.force_login(client_user)
        response = client.post(
            self._get_url(args=[master.pk]),
            {'service_id': service.pk, 'date': next_monday.isoformat(), 'time': '10:00'},
        )
        assert response.status_code == 302
        assert Appointment.objects.filter(client=client_user).count() == 1

    def test_master_cannot_book(self, client, master, service, next_monday):
        """Мастер не может записаться → ошибка."""
        client.force_login(master.user)
        response = client.post(
            self._get_url(args=[master.pk]),
            {'service_id': service.pk, 'date': next_monday.isoformat(), 'time': '10:00'},
        )
        assert response.status_code == 302
        assert Appointment.objects.count() == 0


class TestClientAppointmentsView:
    """Тесты client_appointments_view."""

    def _get_url(self, args: list | None = None):
        return reverse('appointments:client_appointments', args=args)

    def test_anonymous_redirect(self, client):
        """Аноним → редирект на login."""
        response = client.get(self._get_url())
        assert response.status_code == 302

    def test_upcoming(self, client, client_user, master, master_schedule, service, next_monday_datetime):
        """Вкладка upcoming — будущие BOOKED."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(client_user)
        response = client.get(self._get_url())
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
        response = client.get(self._get_url(), {'tab': 'past'})
        assert response.status_code == 200
        assert len(response.context['appointments']) == 1


class TestClientCancelAppointmentView:
    """Тесты client_cancel_appointment_view."""

    def _get_url(self, args: list | None = None):
        return reverse('appointments:client_cancel', args=args)

    def test_get_confirm(self, client, client_user, master, master_schedule, service, next_monday_datetime):
        """GET → страница подтверждения."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(client_user)
        response = client.get(self._get_url(args=[appointment.pk]))
        assert response.status_code == 200

    def test_post_cancel(self, client, client_user, master, master_schedule, service, next_monday_datetime):
        """POST → отмена."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(client_user)
        response = client.post(self._get_url(args=[appointment.pk]))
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
        response = client.post(self._get_url(args=[appointment.pk]))
        assert response.status_code == 302
        appointment.refresh_from_db()
        assert appointment.status == StatusChoices.BOOKED


class TestMasterScheduleView:
    """Тесты master_schedule_view."""

    def _get_url(self, args: list | None = None):
        return reverse('appointments:master_schedule', args=args)

    def test_anonymous_redirect(self, client):
        """Аноним → редирект на login."""
        response = client.get(self._get_url())
        assert response.status_code == 302

    def test_master_get(self, client, master, master_schedule, service, client_user, next_monday_datetime):
        """Мастер → 200, записи на дату."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(master.user)
        response = client.get(
            self._get_url(),
            {'date': next_monday_datetime.date().isoformat()},
        )
        assert response.status_code == 200
        assert len(response.context['appointments']) == 1

    def test_client_denied(self, client, client_user):
        """Клиент → 403."""
        client.force_login(client_user)
        response = client.get(self._get_url())
        assert response.status_code == 403


class TestGuestBookView:
    """Тесты guest_book_view."""

    def _get_url(self, args: list | None = None):
        return reverse('appointments:guest_book', args=args)

    def test_get(self, client, master, service, next_monday):
        """GET → 200, форма."""
        response = client.get(
            self._get_url(args=[master.pk]),
            {'service_id': service.pk, 'date': next_monday.isoformat(), 'time': '10:00'},
        )
        assert response.status_code == 200

    def test_post_success(self, client, master, guest_data, master_schedule, service, next_monday):
        """POST → гостевая запись создана."""
        response = client.post(
            self._get_url(args=[master.pk]),
            {
                'service_id': service.pk,
                'date': next_monday.isoformat(),
                'time': '10:00',
                'guest_name': guest_data.name,
                'guest_phone': guest_data.phone,
            },
        )
        assert response.status_code == 302
        assert Appointment.objects.filter(guest_phone=guest_data.phone).count() == 1

    def test_client_denied(self, client, client_user, master, service, next_monday):
        """Клиент (авторизован) → 403."""
        client.force_login(client_user)
        response = client.get(
            self._get_url(args=[master.pk]),
            {'service_id': service.pk, 'date': next_monday.isoformat(), 'time': '10:00'},
        )
        assert response.status_code == 403

    def test_master_denied(self, client, master, service, next_monday):
        """Мастер → 403."""
        client.force_login(master.user)
        response = client.get(
            self._get_url(args=[master.pk]),
            {'service_id': service.pk, 'date': next_monday.isoformat(), 'time': '10:00'},
        )
        assert response.status_code == 403

    def test_staff_denied(self, client, admin_user, master, service, next_monday):
        """Staff → 403."""
        client.force_login(admin_user)
        response = client.get(
            self._get_url(args=[master.pk]),
            {'service_id': service.pk, 'date': next_monday.isoformat(), 'time': '10:00'},
        )
        assert response.status_code == 403


# ============================================================
# 7. utils.py — AppointmentValidationMixin
# ============================================================

class TestAppointmentValidation:
    """Тесты AppointmentValidationMixin.clean_appointment."""

    # ---------- clean_appointment: базовые проверки ----------

    def test_client_and_guest_both(self, master, service, client_user, guest_data, next_monday_datetime):
        """client + guest → ошибка."""
        appointment = Appointment(
            client=client_user, guest_name=guest_data.name, guest_phone=guest_data.phone,
            master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        with pytest.raises(ValidationError):
            appointment.clean_appointment()

    def test_neither_client_nor_guest(self, master, service, next_monday_datetime):
        """Ни client, ни guest → ошибка."""
        appointment = Appointment(
            client=None, guest_name='', guest_phone='',
            master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        with pytest.raises(ValidationError):
            appointment.clean_appointment()

    def test_missing_base_fields(self, master):
        """Нет master/service/start → ошибка."""
        appointment = Appointment(status=StatusChoices.BOOKED)
        with pytest.raises(ValidationError):
            appointment.clean_appointment()

    # ---------- _validate_guest ----------

    def test_guest_missing_name(self, master, service, guest_data, next_monday_datetime):
        """guest_phone есть, guest_name пуст → ошибка."""
        appointment = Appointment(
            client=None, guest_name='', guest_phone=guest_data.phone,
            master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        errors = {}
        appointment._validate_guest(errors)
        assert 'guest_name' in errors

    def test_guest_missing_phone(self, master, service, guest_data, next_monday_datetime):
        """guest_name есть, guest_phone пуст → ошибка."""
        appointment = Appointment(
            client=None, guest_name=guest_data.name, guest_phone='',
            master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        errors = {}
        appointment._validate_guest(errors)
        assert 'guest_phone' in errors

    # ---------- _validate_user ----------

    def test_user_staff(self, master, service, admin_user, next_monday_datetime):
        """staff нельзя записать."""
        appointment = Appointment(
            client=admin_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        errors = {}
        appointment._validate_user(errors)
        assert 'client' in errors

    def test_user_master(self, master, service, master_user, next_monday_datetime):
        """мастер нельзя записать как клиента."""
        appointment = Appointment(
            client=master_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        errors = {}
        appointment._validate_user(errors)
        assert 'client' in errors

    def test_user_inactive(self, master, service, client_user, next_monday_datetime):
        """неактивный нельзя записать."""
        client_user.is_active = False
        client_user.save()
        appointment = Appointment(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        errors = {}
        appointment._validate_user(errors)
        assert 'client' in errors

    # ---------- _validate_service ----------

    def test_service_inactive(self, master, service, client_user, next_monday_datetime):
        """Неактивная услуга → ошибка."""
        service.is_active = False
        service.save()
        appointment = Appointment(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        errors = {}
        appointment._validate_service(errors)
        assert 'service' in errors

    def test_category_inactive(self, master, service, client_user, category, next_monday_datetime):
        """Неактивная категория → ошибка."""
        category.is_active = False
        category.save()
        appointment = Appointment(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        errors = {}
        appointment._validate_service(errors)
        assert 'service' in errors

    # ---------- _validate_master ----------

    def test_master_inactive(self, master, service, client_user, next_monday_datetime):
        """Неактивный мастер → ошибка."""
        master.is_active = False
        master.save()
        appointment = Appointment(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        errors = {}
        appointment._validate_master(errors)
        assert 'master' in errors

    def test_master_user_inactive(self, master, service, client_user, next_monday_datetime):
        """Неактивный пользователь мастера → ошибка."""
        master.user.is_active = False
        master.user.save()
        appointment = Appointment(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        errors = {}
        appointment._validate_master(errors)
        assert 'master' in errors

    # ---------- _validate_master_service ----------

    def test_master_does_not_provide_service(self, master, category, client_user, next_monday_datetime):
        """Мастер не оказывает услугу → ошибка."""
        other = Service.objects.create(
            name='Другая', price=500, duration=timedelta(minutes=30),
            is_active=True, category=category,
        )
        appointment = Appointment(
            client=client_user, master=master, service=other,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        errors = {}
        appointment._validate_master_service(errors)
        assert 'service' in errors

    # ---------- _validate_status_create ----------

    def test_status_create_not_booked(self, master, service, client_user, next_monday_datetime):
        """Новая запись только BOOKED → ошибка."""
        appointment = Appointment(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.COMPLETED,
        )
        errors = {}
        appointment._validate_status_create(errors)
        assert 'status' in errors

    # ---------- _validate_not_past_time ----------

    def test_past_time(self, master, service, client_user):
        """Прошедшее время → ошибка."""
        appointment = Appointment(
            client=client_user, master=master, service=service,
            start_datetime=_dt(timezone.localdate() - timedelta(days=1), 10, 0),
            status=StatusChoices.BOOKED,
        )
        errors = {}
        appointment._validate_not_past_time(errors)
        assert 'start_datetime' in errors


class TestAppointmentValidationStatusUpdate:
    """Тесты _validate_status_update."""

    def _make_appointment(self, master, service, client_user, next_monday_datetime, status=StatusChoices.BOOKED):
        return Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=status,
        )

    def test_cancel_past_blocked(self, master, service, client_user):
        """CANCELLED для прошедшей → ошибка."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(timezone.localdate() - timedelta(days=1), 10, 0),
            status=StatusChoices.BOOKED,
        )
        appointment.status = StatusChoices.CANCELLED
        errors = {}
        appointment._validate_status_update(errors, Appointment)
        assert 'status' in errors

    def test_cancel_reason_without_cancelled(self, master, service, client_user, next_monday_datetime):
        """cancel_reason без CANCELLED → ошибка."""
        appointment = self._make_appointment(master, service, client_user, next_monday_datetime)
        appointment.cancel_reason = 'Причина'
        errors = {}
        appointment._validate_status_update(errors, Appointment)
        assert 'cancel_reason' in errors

    def test_change_cancelled_status(self, master, service, client_user, next_monday_datetime):
        """Нельзя менять статус CANCELLED → ошибка."""
        appointment = self._make_appointment(master, service, client_user, next_monday_datetime, status=StatusChoices.CANCELLED)
        appointment.status = StatusChoices.BOOKED
        errors = {}
        appointment._validate_status_update(errors, Appointment)
        assert 'status' in errors

    def test_completed_to_booked_blocked(self, master, service, client_user):
        """COMPLETED → BOOKED → ошибка."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(timezone.localdate() - timedelta(days=1), 10, 0),
            status=StatusChoices.COMPLETED,
        )
        appointment.status = StatusChoices.BOOKED
        errors = {}
        appointment._validate_status_update(errors, Appointment)
        assert 'status' in errors

    def test_completed_to_no_show_ok(self, master, service, client_user):
        """COMPLETED → NO_SHOW → ок."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(timezone.localdate() - timedelta(days=1), 10, 0),
            status=StatusChoices.COMPLETED,
        )
        appointment.status = StatusChoices.NO_SHOW
        errors = {}
        appointment._validate_status_update(errors, Appointment)
        assert 'status' not in errors

    def test_completed_for_future_blocked(self, master, service, client_user, next_monday_datetime):
        """COMPLETED для будущей → ошибка."""
        appointment = self._make_appointment(master, service, client_user, next_monday_datetime)
        appointment.status = StatusChoices.COMPLETED
        errors = {}
        appointment._validate_status_update(errors, Appointment)
        assert 'status' in errors

    def test_no_show_for_future_blocked(self, master, service, client_user, next_monday_datetime):
        """NO_SHOW для будущей → ошибка."""
        appointment = self._make_appointment(master, service, client_user, next_monday_datetime)
        appointment.status = StatusChoices.NO_SHOW
        errors = {}
        appointment._validate_status_update(errors, Appointment)
        assert 'status' in errors


class TestAppointmentValidationTimeAvailability:
    """Тесты _validate_master_time_availability."""

    def _make_appointment(self, master, service, client_user, date, hour, minute=0):
        return Appointment(
            client=client_user, master=master, service=service,
            start_datetime=_dt(date, hour, minute),
            status=StatusChoices.BOOKED,
        )

    def test_day_off_exception_blocked(self, master, master_schedule, service, client_user, next_monday):
        """Исключение-выходной → ошибка."""
        ScheduleException.objects.create(
            master=master, date=next_monday, is_working=False, reason='Отпуск',
        )
        appointment = self._make_appointment(master, service, client_user, next_monday, 10, 0)
        errors = {}
        appointment._validate_master_time_availability(errors, Appointment)
        assert 'start_datetime' in errors

    def test_special_hours_within_interval_ok(self, master, master_schedule, service, client_user, next_monday):
        """Особые часы покрывают → ок."""
        ScheduleException.objects.create(
            master=master, date=next_monday,
            is_working=True, start_time=time(12, 0), end_time=time(15, 0),
        )
        appointment = self._make_appointment(master, service, client_user, next_monday, 12, 0)
        errors = {}
        appointment._validate_master_time_availability(errors, Appointment)
        assert 'start_datetime' not in errors

    def test_special_hours_outside_interval_blocked(self, master, master_schedule, service, client_user, next_monday):
        """Особые часы не покрывают → ошибка."""
        ScheduleException.objects.create(
            master=master, date=next_monday,
            is_working=True, start_time=time(12, 0), end_time=time(15, 0),
        )
        appointment = self._make_appointment(master, service, client_user, next_monday, 10, 0)
        errors = {}
        appointment._validate_master_time_availability(errors, Appointment)
        assert 'start_datetime' in errors

    def test_no_schedule_day(self, master, master_schedule, service, client_user, next_monday):
        """Выходной по расписанию → ошибка."""
        sunday = next_monday + timedelta(days=6)
        appointment = self._make_appointment(master, service, client_user, sunday, 10, 0)
        errors = {}
        appointment._validate_master_time_availability(errors, Appointment)
        assert 'start_datetime' in errors

    def test_outside_working_hours(self, master, master_schedule, service, client_user, next_monday):
        """Выход за рамки рабочего времени → ошибка."""
        appointment = self._make_appointment(master, service, client_user, next_monday, 8, 0)
        errors = {}
        appointment._validate_master_time_availability(errors, Appointment)
        assert 'start_datetime' in errors

    def test_overlapping_existing(self, master, master_schedule, service, client_user, next_monday_datetime):
        """Пересечение с активной записью → ошибка."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        appointment = self._make_appointment(master, service, client_user, next_monday_datetime.date(), 10, 30)
        errors = {}
        appointment._validate_master_time_availability(errors, Appointment)
        assert 'start_datetime' in errors

    def test_cancelled_not_overlapping(self, master, master_schedule, service, client_user, next_monday_datetime):
        """CANCELLED не считается пересечением."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.CANCELLED,
        )
        appointment = self._make_appointment(master, service, client_user, next_monday_datetime.date(), 10, 0)
        errors = {}
        appointment._validate_master_time_availability(errors, Appointment)
        assert 'start_datetime' not in errors


# ============================================================
# 8. services.py — prepare_booking_context
# ============================================================

class TestPrepareBookingContext:
    """Тесты prepare_booking_context."""

    def _post(self, rf, master_id, data):
        return rf.post(f'/appointments/guest/book/{master_id}/', data)

    def _get(self, rf, master_id, params):
        return rf.get(f'/appointments/guest/book/{master_id}/', params)

    def test_post_valid(self, rf, master, master_schedule, service, next_monday):
        """POST валид → ([], data, redirect_url)."""
        request = self._post(rf, master.pk, {
            'service_id': service.pk,
            'date': next_monday.isoformat(),
            'time': '10:00',
        })
        errors, data, redirect_url = prepare_booking_context(request, master.pk)
        assert errors == []
        assert data['master'] == master
        assert data['service'] == service
        assert data['date'] == next_monday.isoformat()
        assert data['time'] == '10:00'
        assert data['start_datetime'] == _dt(next_monday, 10, 0)
        assert redirect_url

    def test_get_valid(self, rf, master, master_schedule, service, next_monday):
        """GET валид → ([], data, redirect_url)."""
        request = self._get(rf, master.pk, {
            'service_id': service.pk,
            'date': next_monday.isoformat(),
            'time': '10:00',
        })
        errors, data, redirect_url = prepare_booking_context(request, master.pk)
        assert errors == []
        assert data['master'] == master
        assert data['service'] == service

    def test_missing_service_id(self, rf, master, next_monday):
        """Нет service_id → ошибка, data={}."""
        request = self._post(rf, master.pk, {
            'date': next_monday.isoformat(),
            'time': '10:00',
        })
        errors, data, redirect_url = prepare_booking_context(request, master.pk)
        assert len(errors) > 0
        assert data == {}
        assert redirect_url

    def test_missing_date_time(self, rf, master, service):
        """Нет date/time → ошибка."""
        request = self._post(rf, master.pk, {'service_id': service.pk})
        errors, data, redirect_url = prepare_booking_context(request, master.pk)
        assert len(errors) > 0
        assert data == {}

    def test_invalid_service_id(self, rf, master, next_monday):
        """service_id не число → ошибка."""
        request = self._post(rf, master.pk, {
            'service_id': 'abc',
            'date': next_monday.isoformat(),
            'time': '10:00',
        })
        errors, data, redirect_url = prepare_booking_context(request, master.pk)
        assert len(errors) > 0
        assert data == {}

    def test_invalid_date_format(self, rf, master, service):
        """Невалидный формат даты → ошибка."""
        request = self._post(rf, master.pk, {
            'service_id': service.pk,
            'date': 'invalid',
            'time': '10:00',
        })
        errors, data, redirect_url = prepare_booking_context(request, master.pk)
        assert any('формат' in error.lower() for error in errors)
        assert data == {}

    def test_invalid_time_format(self, rf, master, service, next_monday):
        """Невалидный формат времени → ошибка."""
        request = self._post(rf, master.pk, {
            'service_id': service.pk,
            'date': next_monday.isoformat(),
            'time': 'invalid',
        })
        errors, data, redirect_url = prepare_booking_context(request, master.pk)
        assert any('формат' in error.lower() for error in errors)
        assert data == {}

    def test_past_time(self, rf, master, master_schedule, service):
        """Прошедшее время → ошибка."""
        past_date = (timezone.localdate() - timedelta(days=1)).isoformat()
        request = self._post(rf, master.pk, {
            'service_id': service.pk,
            'date': past_date,
            'time': '10:00',
        })
        errors, data, redirect_url = prepare_booking_context(request, master.pk)
        assert any('прошедшее' in error.lower() for error in errors)
        assert data == {}

    def test_master_not_found(self, rf, service, next_monday):
        """Несуществующий мастер → 404."""
        request = self._post(rf, 999999, {
            'service_id': service.pk,
            'date': next_monday.isoformat(),
            'time': '10:00',
        })
        with pytest.raises(Http404):
            prepare_booking_context(request, 999999)

    def test_master_inactive(self, rf, master, master_schedule, service, next_monday):
        """Неактивный мастер → 404."""
        master.is_active = False
        master.save()
        request = self._post(rf, master.pk, {
            'service_id': service.pk,
            'date': next_monday.isoformat(),
            'time': '10:00',
        })
        with pytest.raises(Http404):
            prepare_booking_context(request, master.pk)

    def test_service_not_provided_by_master(self, rf, master, master_schedule, category, next_monday):
        """Услуга не у мастера → 404."""
        other = Service.objects.create(
            name='Другая', price=500, duration=timedelta(minutes=30),
            is_active=True, category=category,
        )
        request = self._post(rf, master.pk, {
            'service_id': other.pk,
            'date': next_monday.isoformat(),
            'time': '10:00',
        })
        with pytest.raises(Http404):
            prepare_booking_context(request, master.pk)

    def test_service_inactive(self, rf, master, master_schedule, service_inactive, next_monday):
        """Неактивная услуга → 404."""
        request = self._post(rf, master.pk, {
            'service_id': service_inactive.pk,
            'date': next_monday.isoformat(),
            'time': '10:00',
        })
        with pytest.raises(Http404):
            prepare_booking_context(request, master.pk)

    def test_redirect_url_contains_params(self, rf, master, service, next_monday):
        """redirect_url содержит service_id и date (если есть)."""
        request = self._post(rf, master.pk, {
            'service_id': service.pk,
            'date': next_monday.isoformat(),
            'time': '10:00',
        })
        _, _, redirect_url = prepare_booking_context(request, master.pk)
        assert f'service_id={service.pk}' in redirect_url
        assert f'date={next_monday.isoformat()}' in redirect_url

    def test_redirect_url_default_viewname(self, rf, master, service, next_monday):
        """redirect_url → masters:master_detail (default)."""
        request = self._post(rf, master.pk, {
            'service_id': service.pk,
            'date': next_monday.isoformat(),
            'time': '10:00',
        })
        _, _, redirect_url = prepare_booking_context(request, master.pk)
        assert reverse('masters:master_detail', args=[master.pk]) in redirect_url

    def test_redirect_url_custom_viewname(self, rf, master, service, next_monday):
        """redirect_url → кастомный viewname."""
        request = self._post(rf, master.pk, {
            'service_id': service.pk,
            'date': next_monday.isoformat(),
            'time': '10:00',
        })
        _, _, redirect_url = prepare_booking_context(
            request, master.pk, viewname='admin_panel:guest_book'
        )
        assert reverse('admin_panel:guest_book', args=[master.pk]) in redirect_url

    def test_post_empty_params(self, rf, master):
        """POST без параметров → ошибка (source=POST)."""
        request = self._post(rf, master.pk, {})
        errors, data, redirect_url = prepare_booking_context(request, master.pk)
        assert len(errors) > 0
        assert data == {}
