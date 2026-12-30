import pytest

from datetime import datetime, time, timedelta
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from apps.appointments.models import Appointment
from apps.core.choices import StatusChoices
from apps.masters.models import ScheduleException
from apps.admin_panel.views import get_appointments_for_date


User = get_user_model()
pytestmark = pytest.mark.django_db


def _dt(date, hour, minute=0):
    """Aware datetime для даты + времени в локальной TZ."""
    naive = datetime.combine(date, time(hour, minute))
    return timezone.make_aware(naive, timezone.get_current_timezone())


# ============================================================
# 0. Права — @admin_required
# ============================================================

class TestAdminRequired:
    """Тесты @admin_required на вьюхах admin_panel."""

    def _get_url(self, args: list | None = None):
        return reverse('admin_panel:appointment_list', args=args)

    def test_anonymous_redirect(self, client):
        """Аноним → редирект на login."""
        response = client.get(self._get_url())
        assert response.status_code == 302
        assert reverse('users:login') in response.url

    def test_client_denied(self, client, client_user):
        """Клиент → 403."""
        client.force_login(client_user)
        response = client.get(self._get_url())
        assert response.status_code == 403

    def test_master_denied(self, client, master):
        """Мастер → 403."""
        client.force_login(master.user)
        response = client.get(self._get_url())
        assert response.status_code == 403

    def test_staff_ok(self, client, admin_user):
        """Staff → 200."""
        client.force_login(admin_user)
        response = client.get(self._get_url())
        assert response.status_code == 200


# ============================================================
# 1. master_list_view
# ============================================================

class TestMasterListView:
    """Тесты master_list_view."""

    def _get_url(self, args: list | None = None):
        return reverse('admin_panel:master_list', args=args)

    def test_get(self, client, admin_user, master, service):
        """GET → 200, мастер в контексте."""
        client.force_login(admin_user)
        response = client.get(self._get_url())
        assert response.status_code == 200
        assert master in response.context['masters']

    def test_inactive_master_excluded(self, client, admin_user, master, service):
        """Неактивный мастер не попадает."""
        master.is_active = False
        master.save()
        client.force_login(admin_user)
        response = client.get(self._get_url())
        assert master not in response.context['masters']


# ============================================================
# 2. services_by_master_view
# ============================================================

class TestServicesByMasterView:
    """Тесты services_by_master_view."""

    def _get_url(self, args: list | None = None):
        return reverse('admin_panel:master_services', args=args)

    def test_get(self, client, admin_user, master, service):
        """GET → 200, услуги мастера."""
        client.force_login(admin_user)
        response = client.get(self._get_url(args=[master.pk]))
        assert response.status_code == 200
        assert service in response.context['services']
        assert response.context['master'] == master

    def test_404_master(self, client, admin_user):
        """Несуществующий мастер → 404."""
        client.force_login(admin_user)
        response = client.get(self._get_url(args=[999999]))
        assert response.status_code == 404

    def test_return_url_default(self, client, admin_user, master, service):
        """return_url по умолчанию → admin_panel:master_list."""
        client.force_login(admin_user)
        response = client.get(self._get_url(args=[master.pk]))
        assert response.context['return_url'] == reverse('admin_panel:master_list')


# ============================================================
# 3. update_appointment_status_view
# ============================================================

class TestUpdateAppointmentStatusView:
    """Тесты update_appointment_status_view."""

    def _get_url(self, args: list | None = None):
        return reverse('admin_panel:appointment_update_status', args=args)

    def test_get_not_allowed(self, client, admin_user, master, service, client_user, next_monday_datetime):
        """GET → 405 (require_POST)."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.get(self._get_url(args=[appointment.pk]))
        assert response.status_code == 405

    def test_post_completed(self, client, admin_user, master, service, client_user):
        """POST completed для прошедшей записи → статус изменён."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(timezone.localdate() - timedelta(days=1), 10, 0),
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.post(
            self._get_url(args=[appointment.pk]),
            {'status': StatusChoices.COMPLETED},
        )
        assert response.status_code == 302
        appointment.refresh_from_db()
        assert appointment.status == StatusChoices.COMPLETED

    def test_post_invalid_status(self, client, admin_user, master, service, client_user, next_monday_datetime):
        """POST недопустимый статус → статус не изменён."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.post(
            self._get_url(args=[appointment.pk]),
            {'status': StatusChoices.COMPLETED},
        )
        assert response.status_code == 302
        appointment.refresh_from_db()
        assert appointment.status == StatusChoices.BOOKED

    def test_post_cancelled_not_allowed(self, client, admin_user, master, service, client_user, next_monday_datetime):
        """POST для отменённой → статус не изменён."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.CANCELLED,
        )
        client.force_login(admin_user)
        response = client.post(
            self._get_url(args=[appointment.pk]),
            {'status': StatusChoices.COMPLETED},
        )
        assert response.status_code == 302
        appointment.refresh_from_db()
        assert appointment.status == StatusChoices.CANCELLED


# ============================================================
# 4. appointment_list_view
# ============================================================

class TestAppointmentListView:
    """Тесты appointment_list_view (фильтры + поиск)."""

    def _get_url(self, args: list | None = None):
        return reverse('admin_panel:appointment_list', args=args)

    def test_get(self, client, admin_user, master, service, client_user, next_monday_datetime):
        """GET → 200, запись в контексте."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.get(self._get_url())
        assert response.status_code == 200
        assert len(response.context['appointments']) == 1

    def test_filter_by_date(self, client, admin_user, master, service, client_user, next_monday_datetime):
        """?date=... → фильтр по дате."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.get(
            self._get_url(),
            {'date': next_monday_datetime.date().isoformat()},
        )
        assert len(response.context['appointments']) == 1

    def test_filter_by_master(self, client, admin_user, master, service, client_user, next_monday_datetime):
        """?master_id=... → фильтр по мастеру."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.get(
            self._get_url(),
            {'master_id': master.pk},
        )
        assert len(response.context['appointments']) == 1

    def test_filter_by_status(self, client, admin_user, master, service, client_user, next_monday_datetime):
        """?status=booked → фильтр по статусу."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.get(
            self._get_url(),
            {'status': StatusChoices.BOOKED},
        )
        assert len(response.context['appointments']) == 1

    def test_search_by_client_email(self, client, admin_user, master, service, client_user, next_monday_datetime):
        """?q=email → поиск по email клиента."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.get(
            self._get_url(),
            {'q': client_user.email},
        )
        assert len(response.context['appointments']) == 1

    def test_search_by_guest_phone(self, client, admin_user, master, guest_data, service, next_monday_datetime):
        """?q=phone → поиск по телефону гостя."""
        Appointment.objects.create(
            client=None, guest_name=guest_data.name, guest_phone=guest_data.phone,
            master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.get(
            self._get_url(),
            {'q': guest_data.phone[:5]},
        )
        assert len(response.context['appointments']) == 1

    def test_search_by_master_name(self, client, admin_user, master, service, client_user, next_monday_datetime):
        """?q=имя мастера → поиск по мастеру."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.get(
            self._get_url(),
            {'q': master.user.first_name},
        )
        assert len(response.context['appointments']) == 1

    def test_search_no_results(self, client, admin_user):
        """?q=nonexistent → пустой результат."""
        client.force_login(admin_user)
        response = client.get(
            self._get_url(),
            {'q': 'nonexistent-query-xyz'},
        )
        assert len(response.context['appointments']) == 0


# ============================================================
# 5. cancel_appointment_view
# ============================================================

class TestCancelAppointmentView:
    """Тесты cancel_appointment_view."""

    def _get_url(self, args: list | None = None):
        return reverse('admin_panel:appointment_cancel', args=args)

    def test_get_confirm(self, client, admin_user, master, service, client_user, next_monday_datetime):
        """GET → страница подтверждения."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.get(self._get_url(args=[appointment.pk]))
        assert response.status_code == 200

    def test_post_cancel(self, client, admin_user, master, service, client_user, next_monday_datetime):
        """POST → запись отменена."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.post(
            self._get_url(args=[appointment.pk]),
            {'reason': 'Клиент попросил'},
        )
        assert response.status_code == 302
        appointment.refresh_from_db()
        assert appointment.status == StatusChoices.CANCELLED
        assert appointment.cancel_reason == 'Клиент попросил'

    def test_cancel_past_not_allowed(self, client, admin_user, master, service, client_user):
        """Прошедшую запись нельзя отменить."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(timezone.localdate() - timedelta(days=1), 10, 0),
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.post(self._get_url(args=[appointment.pk]))
        assert response.status_code == 302
        appointment.refresh_from_db()
        assert appointment.status == StatusChoices.BOOKED


# ============================================================
# 6. master_schedule_view (admin)
# ============================================================

class TestMasterScheduleView:
    """Тесты master_schedule_view (админ)."""

    def _get_url(self, args: list | None = None):
        return reverse('admin_panel:master_schedule', args=args)

    def test_get(self, client, admin_user, master, master_schedule):
        """GET → 200, расписание в контексте."""
        client.force_login(admin_user)
        response = client.get(self._get_url(args=[master.pk]))
        assert response.status_code == 200
        assert 'schedules' in response.context

    def test_exception_dates_json(self, client, admin_user, master, next_monday):
        """exception_dates_json в контексте."""
        ScheduleException.objects.create(
            master=master, date=next_monday, is_working=False,
        )
        client.force_login(admin_user)
        response = client.get(self._get_url(args=[master.pk]))
        assert next_monday.isoformat() in response.context['exception_dates_json']

    def test_404_master(self, client, admin_user):
        """Несуществующий мастер → 404."""
        client.force_login(admin_user)
        response = client.get(self._get_url(args=[999999]))
        assert response.status_code == 404


# ============================================================
# 7. create_schedule_exception_view
# ============================================================

class TestCreateScheduleExceptionView:
    """Тесты create_schedule_exception_view."""

    def _get_url(self, args: list | None = None):
        return reverse('admin_panel:schedule_exception_add', args=args)

    def test_get(self, client, admin_user, master, master_schedule):
        """GET → 200, форма."""
        client.force_login(admin_user)
        response = client.get(self._get_url(args=[master.pk]))
        assert response.status_code == 200
        assert 'form' in response.context

    def test_post_valid(self, client, admin_user, master, master_schedule, next_monday):
        """POST валид → исключение создано."""
        client.force_login(admin_user)
        response = client.post(
            self._get_url(args=[master.pk]),
            {
                'date': next_monday.isoformat(),
                'is_working': True,
                'start_time': '10:00',
                'end_time': '18:00',
                'reason': 'Особые часы',
            },
        )
        assert response.status_code == 302
        assert ScheduleException.objects.filter(master=master, date=next_monday).exists()

    def test_exception_dates_json_in_context(self, client, admin_user, master, next_monday):
        """exception_dates_json в контексте (подсветка занятых дат)."""
        ScheduleException.objects.create(
            master=master, date=next_monday, is_working=False,
        )
        client.force_login(admin_user)
        response = client.get(self._get_url(args=[master.pk]))
        assert next_monday.isoformat() in response.context['exception_dates_json']


# ============================================================
# 8. delete_schedule_exception_view
# ============================================================

class TestDeleteScheduleExceptionView:
    """Тесты delete_schedule_exception_view."""

    def _get_url(self, args: list | None = None):
            return reverse('admin_panel:schedule_exception_delete', args=args)

    def test_get_confirm(self, client, admin_user, master, next_monday):
        """GET → страница подтверждения."""
        schedule_exception = ScheduleException.objects.create(
            master=master, date=next_monday, is_working=False,
        )
        client.force_login(admin_user)
        response = client.get(
           self._get_url(args=[master.pk, schedule_exception.pk])
        )
        assert response.status_code == 200

    def test_post_delete(self, client, admin_user, master, next_monday):
        """POST → исключение удалено."""
        schedule_exception = ScheduleException.objects.create(
            master=master, date=next_monday, is_working=False,
        )
        client.force_login(admin_user)
        response = client.post(
            self._get_url(args=[master.pk, schedule_exception.pk])
        )
        assert response.status_code == 302
        assert not ScheduleException.objects.filter(pk=schedule_exception.pk).exists()

    def test_delete_with_appointments_blocked(
        self, client, admin_user, master, master_schedule, service, client_user, next_monday_datetime
    ):
        """Удаление с активными записями → не удалено."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        schedule_exception = ScheduleException.objects.create(
            master=master, date=next_monday_datetime.date(), is_working=True,
            start_time=time(10, 0), end_time=time(18, 0),
        )
        client.force_login(admin_user)
        response = client.post(
            self._get_url(args=[master.pk, schedule_exception.pk])
        )
        assert response.status_code == 302
        assert ScheduleException.objects.filter(pk=schedule_exception.pk).exists()


# ============================================================
# 9. admin_user_detail_view
# ============================================================

class TestAdminUserDetailView:
    """Тесты admin_user_detail_view."""

    def _get_url(self, args: list | None = None):
        return reverse('admin_panel:user_detail', args=args)

    def test_get_client(self, client, admin_user, client_user):
        """GET клиента → 200."""
        client.force_login(admin_user)
        response = client.get(self._get_url(args=[client_user.pk]))
        assert response.status_code == 200
        assert response.context['user_obj'] == client_user

    def test_client_appointments_by_date(self, client, admin_user, client_user, master, service, next_monday_datetime):
        """Записи клиента фильтруются по дате."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.get(
            self._get_url(args=[client_user.pk]),
            {'date': next_monday_datetime.date().isoformat()}
        )
        assert len(response.context['client_appointments']) == 1

    def test_appointment_dates_json(self, client, admin_user, client_user, master, service, next_monday_datetime):
        """appointment_dates_json содержит дату записи."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.get(self._get_url(args=[client_user.pk]))
        assert next_monday_datetime.date().isoformat() in response.context['appointment_dates_json']


# ============================================================
# 10. admin_guest_detail_view
# ============================================================

class TestAdminGuestDetailView:
    """Тесты admin_guest_detail_view."""

    def _get_url(self, args: list | None = None):
        return reverse('admin_panel:guest_detail', args=args)

    def test_get_guest(self, client, admin_user, master, service, guest_data, next_monday_datetime):
        """GET гостя → 200, все записи по телефону."""
        appointment = Appointment.objects.create(
            client=None, guest_name=guest_data.name, guest_phone=guest_data.phone,
            master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.get(
            self._get_url(args=[appointment.pk]),
            {'date': next_monday_datetime.date().isoformat()},
        )
        assert response.status_code == 200
        assert len(response.context['guest_appointments']) == 1

    def test_redirect_to_user_detail_for_client(self, client, admin_user, master, service, client_user, next_monday_datetime):
        """Запись с client → редирект на user_detail."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.get(self._get_url(args=[appointment.pk]))
        assert response.status_code == 302
        assert reverse('admin_panel:user_detail', args=[client_user.pk]) in response.url

    def test_redirect_keeps_return_url(self, client, admin_user, master, service, client_user, next_monday_datetime):
        """Редирект сохраняет return_url."""
        appointment = Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        client.force_login(admin_user)
        response = client.get(
            self._get_url(args=[appointment.pk]),
            {'return_url': '/custom/'},
        )
        assert response.status_code == 302
        assert 'return_url=' in response.url


# ============================================================
# 11. admin_guest_book_view
# ============================================================

class TestAdminGuestBookView:
    """Тесты admin_guest_book_view."""

    def _get_url(self, args: list | None = None):
        return reverse('admin_panel:guest_book', args=args)

    def test_get(self, client, admin_user, master, master_schedule, service, next_monday):
        """GET → 200, форма."""
        client.force_login(admin_user)
        response = client.get(
            self._get_url(args=[master.pk]),
            {'service_id': service.pk, 'date': next_monday.isoformat(), 'time': '10:00'},
        )
        assert response.status_code == 200

    def test_post_success(self, client, admin_user, master, guest_data, master_schedule, service, next_monday):
        """POST → гостевая запись создана."""
        client.force_login(admin_user)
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


# ============================================================
# 12. utils.py — get_appointments_for_date
# ============================================================

class TestGetAppointmentsForDate:
    """Тесты get_appointments_for_date."""

    def test_default_today(self, rf, client_user):
        """Без ?date= → сегодня."""
        request = rf.get('/')
        base = Appointment.objects.filter(client=client_user)
        queryset, selected_date, dates_json = get_appointments_for_date(request, base)
        assert selected_date == timezone.localdate()

    def test_filter_by_date(self, rf, master, service, client_user, next_monday_datetime):
        """?date=... → фильтр по дате."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        request = rf.get('/', {'date': next_monday_datetime.date().isoformat()})
        base = Appointment.objects.filter(client=client_user)
        queryset, selected_date, dates_json = get_appointments_for_date(request, base)
        assert selected_date == next_monday_datetime.date()
        assert queryset.count() == 1

    def test_invalid_date_fallback(self, rf, client_user):
        """Невалидный ?date= → сегодня."""
        request = rf.get('/', {'date': 'invalid'})
        base = Appointment.objects.filter(client=client_user)
        queryset, selected_date, dates_json = get_appointments_for_date(request, base)
        assert selected_date == timezone.localdate()

    def test_dates_json(self, rf, master, service, client_user, next_monday_datetime):
        """appointment_dates_json содержит дату."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        request = rf.get('/')
        base = Appointment.objects.filter(client=client_user)
        queryset, selected_date, dates_json = get_appointments_for_date(request, base)
        assert next_monday_datetime.date().isoformat() in dates_json
