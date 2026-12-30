import pytest

from datetime import time, timedelta
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import ProtectedError
from django.urls import reverse
from django.utils import timezone

from apps.appointments.models import Appointment
from apps.core.choices import StatusChoices
from apps.masters.models import Master, WorkSchedule, ScheduleException
from apps.masters.forms import ScheduleExceptionForm
from apps.masters.utils import (
    get_available_masters,
    get_working_dates,
)


User = get_user_model()
pytestmark = pytest.mark.django_db


# ============================================================
# 1. models.py — Master
# ============================================================

class TestMaster:
    """Тесты модели Master."""

    def test_str(self, master):
        """__str__ возвращает имя пользователя."""
        assert str(master) == master.user.name_display

    def test_is_available(self, master):
        """is_available = is_active and user.is_active."""
        assert master.is_available is True

    def test_is_available_inactive_master(self, master):
        """is_available = False при is_active=False."""
        master.is_active = False
        master.save()
        assert master.is_available is False

    def test_is_available_inactive_user(self, master):
        """is_available = False при user.is_active=False."""
        master.user.is_active = False
        master.user.save()
        assert master.is_available is False

    def test_manager_select_related_user(self, master, django_assert_num_queries):
        """MasterManager делает select_related('user')."""
        with django_assert_num_queries(1):
            master = Master.objects.get(pk=master.pk)
            # select_related не делает запрос при доступе к user
            assert master.user == master.user


# ============================================================
# 2. models.py — WorkSchedule
# ============================================================

class TestWorkSchedule:
    """Тесты модели WorkSchedule."""

    def test_str_working(self, master):
        """__str__ для рабочего дня."""
        workschedule = WorkSchedule.objects.create(
            master=master, day_of_week=0,
            start_time=time(10, 0), end_time=time(18, 0),
            is_working=True,
        )
        assert 'Понедельник' in str(workschedule)
        assert '10:00-18:00' in str(workschedule)

    def test_str_day_off(self, master):
        """__str__ для выходного."""
        workschedule = WorkSchedule.objects.create(
            master=master, day_of_week=6, is_working=False,
        )
        assert 'Выходной' in str(workschedule)

    def test_is_working_display(self, master):
        """is_working_display."""
        workschedule = WorkSchedule.objects.create(
            master=master, day_of_week=0,
            start_time=time(10, 0), end_time=time(18, 0), is_working=True,
        )
        assert workschedule.is_working_display == 'Рабочий'
        workschedule.is_working = False
        assert workschedule.is_working_display == 'Выходной'

    def test_unique_master_day(self, master):
        """UniqueConstraint(master, day_of_week) → IntegrityError."""
        WorkSchedule.objects.create(
            master=master, day_of_week=0,
            start_time=time(10, 0), end_time=time(18, 0), is_working=True,
        )
        with pytest.raises(IntegrityError):
            WorkSchedule.objects.create(
                master=master, day_of_week=0,
                start_time=time(10, 0), end_time=time(18, 0), is_working=True,
            )

    def test_clean_working_hours_start_after_end(self, master):
        """clean_working_hours: start >= end → ValidationError."""
        workschedule = WorkSchedule(
            master=master, day_of_week=0,
            start_time=time(18, 0), end_time=time(10, 0), is_working=True,
        )
        with pytest.raises(ValidationError):
            workschedule.clean_working_hours()

    def test_clean_working_hours_missing(self, master):
        """clean_working_hours: без start/end → ValidationError."""
        workschedule = WorkSchedule(master=master, day_of_week=0, is_working=True)
        with pytest.raises(ValidationError):
            workschedule.clean_working_hours()

    def test_clean_working_hours_day_off_resets(self, master):
        """clean_working_hours: is_working=False → обнуляет времена."""
        workschedule = WorkSchedule(
            master=master, day_of_week=6,
            start_time=time(10, 0), end_time=time(18, 0), is_working=False,
        )
        workschedule.clean_working_hours()
        assert workschedule.start_time is None
        assert workschedule.end_time is None

    def test_clean_day_of_week_unique(self, master):
        """clean_day_of_week: дубль → ValidationError."""
        WorkSchedule.objects.create(
            master=master, day_of_week=0,
            start_time=time(10, 0), end_time=time(18, 0), is_working=True,
        )
        workschedule = WorkSchedule(
            master=master, day_of_week=0,
            start_time=time(10, 0), end_time=time(18, 0), is_working=True,
        )
        with pytest.raises(ValidationError):
            workschedule.clean_day_of_week()


# ============================================================
# 3. models.py — ScheduleException
# ============================================================

class TestScheduleException:
    """Тесты модели ScheduleException."""

    def test_str_working(self, master):
        """__str__ для особых часов."""
        schedule_exception = ScheduleException.objects.create(
            master=master, date=timezone.localdate(),
            is_working=True, start_time=time(10, 0), end_time=time(18, 0),
        )
        assert '10:00' in str(schedule_exception)
        assert '18:00' in str(schedule_exception)

    def test_str_day_off(self, master):
        """__str__ для выходного."""
        schedule_exception = ScheduleException.objects.create(
            master=master, date=timezone.localdate(), is_working=False,
        )
        assert 'Выходной' in str(schedule_exception)

    def test_is_working_display(self, master):
        """is_working_display."""
        schedule_exception = ScheduleException(
            master=master, date=timezone.localdate(), is_working=True,
        )
        assert schedule_exception.is_working_display == 'Рабочий'
        schedule_exception.is_working = False
        assert schedule_exception.is_working_display == 'Выходной'

    def test_unique_master_date(self, master):
        """UniqueConstraint(master, date) → IntegrityError."""
        ScheduleException.objects.create(
            master=master, date=timezone.localdate(), is_working=False,
        )
        with pytest.raises(IntegrityError):
            ScheduleException.objects.create(
                master=master, date=timezone.localdate(), is_working=False,
            )

    def test_delete_with_appointments_raises(self, master, master_schedule, service, client_user, next_monday_datetime):
        """delete() с активными записями → ProtectedError."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        schedule_exception = ScheduleException.objects.create(
            master=master, date=next_monday_datetime.date(), is_working=True,
            start_time=time(10, 0), end_time=time(18, 0),
        )
        with pytest.raises(ProtectedError):
            schedule_exception.delete()

    def test_delete_without_appointments_ok(self, master, next_monday):
        """delete() без записей → ок."""
        schedule_exception = ScheduleException.objects.create(
            master=master, date=next_monday, is_working=False,
        )
        schedule_exception.delete()
        assert not ScheduleException.objects.filter(pk=schedule_exception.pk).exists()


# ============================================================
# 4. utils.py — валидация ScheduleException
# ============================================================

class TestScheduleExceptionValidation:
    """Тесты ScheduleExceptionValidationMixin."""

    def test_create_day_off_with_appointments_blocked(
        self, master, master_schedule, service, client_user, next_monday_datetime
    ):
        """Создание выходного при активных записях → ValidationError."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        schedule_exception = ScheduleException(
            master=master, date=next_monday_datetime.date(), is_working=False,
        )
        with pytest.raises(ValidationError):
            schedule_exception.validate_can_create()

    def test_create_special_hours_outside_interval_blocked(
        self, master, master_schedule, service, client_user, next_monday_datetime
    ):
        """Особые часы не покрывают записи → ValidationError."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        schedule_exception = ScheduleException(
            master=master, date=next_monday_datetime.date(), is_working=True,
            start_time=time(14, 0), end_time=time(16, 0),
        )
        with pytest.raises(ValidationError):
            schedule_exception.validate_can_create()

    def test_create_special_hours_covering_appointments_ok(
        self, master, master_schedule, service, client_user, next_monday_datetime
    ):
        """Особые часы покрывают записи → ок."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        schedule_exception = ScheduleException(
            master=master, date=next_monday_datetime.date(), is_working=True,
            start_time=time(9, 0), end_time=time(14, 0),
        )
        schedule_exception.validate_can_create()  # не бросает

    def test_delete_with_appointments_blocked(
        self, master, master_schedule, service, client_user, next_monday_datetime
    ):
        """validate_can_delete с пересекающимися записями → ProtectedError."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        schedule_exception = ScheduleException.objects.create(
            master=master, date=next_monday_datetime.date(), is_working=True,
            start_time=time(9, 0), end_time=time(14, 0),
        )
        with pytest.raises(ProtectedError):
            schedule_exception.validate_can_delete()

    def test_delete_without_appointments_ok(self, master, next_monday):
        """validate_can_delete без записей → ок."""
        schedule_exception = ScheduleException(
            master=master, date=next_monday, is_working=True,
            start_time=time(11, 0), end_time=time(14, 0),
        )
        schedule_exception.validate_can_delete()  # не бросает


# ============================================================
# 5. utils.py — MasterValidationMixin
# ============================================================

class TestMasterValidation:
    """Тесты MasterValidationMixin.clean_user."""

    def test_create_master_with_active_user(self, master_user):
        """Создание мастера с активным пользователем — ок."""
        master = Master(user=master_user, is_active=True)
        master.clean_user()  # не бросает

    def test_create_master_with_inactive_user(self, master_user):
        """Создание мастера с неактивным пользователем → ValidationError."""
        master_user.is_active = False
        master_user.save()
        master = Master(user=master_user, is_active=True)
        with pytest.raises(ValidationError):
            master.clean_user()

    def test_create_master_for_staff(self, admin_user):
        """Создание мастера для staff → ValidationError."""
        master = Master(user=admin_user, is_active=True)
        with pytest.raises(ValidationError):
            master.clean_user()

    def test_create_master_with_appointments(self, client_user, master, next_monday_datetime, service):
        """Создание мастера для пользователя с записями → ValidationError."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=next_monday_datetime,
            status=StatusChoices.BOOKED,
        )
        master = Master(user=client_user, is_active=True)
        with pytest.raises(ValidationError):
            master.clean_user()

    def test_create_master_already_master(self, master):
        """Создание второго профиля мастера → ValidationError."""
        master = Master(user=master.user, is_active=True)
        with pytest.raises(ValidationError):
            master.clean_user()


# ============================================================
# 6. utils.py — get_available_masters
# ============================================================

class TestGetAvailableMasters:
    """Тесты get_available_masters."""

    def test_all(self, master, service):
        """Все активные мастера с активными услугами."""
        masters_queryset = get_available_masters()
        assert master in masters_queryset

    def test_inactive_master_excluded(self, master, service):
        """Неактивный мастер не попадает."""
        master.is_active = False
        master.save()
        masters_queryset = get_available_masters()
        assert master not in masters_queryset

    def test_master_without_services_excluded(self, master, service):
        """Мастер без услуг не попадает."""
        master.services.clear()
        masters_queryset = get_available_masters()
        assert master not in masters_queryset

    def test_master_with_inactive_services_excluded(self, master, service, service_inactive):
        """Мастер с неактивной услугой не попадает."""
        master.services.clear()
        master.services.add(service_inactive)
        masters_queryset = get_available_masters()
        assert master not in masters_queryset

    def test_master_with_inactive_category_for_services_excluded(self, master, service, category):
        """Мастер с неактивной категорией на услугу не попадает."""
        category.is_active = False
        category.save()
        masters_queryset = get_available_masters()
        assert master not in masters_queryset

    def test_filter_by_service(self, master, service):
        """service=... → только мастера, оказывающие услугу."""
        other_master = Master.objects.create(
            user=User.objects.create(
                email='other_master@example.com',
                first_name='Other_master',
                phone='+79990000010',
                password='master12345',
            ),
            is_active=True,
        )
        masters_queryset = get_available_masters(service=service)
        assert master in masters_queryset
        assert other_master not in masters_queryset

    def test_filter_by_other_service(self, master, category):
        """service=... (другая) → мастер не попадает."""
        from apps.services.models import Service
        other_service = Service.objects.create(
            name='Другая', price=500, duration=timedelta(minutes=30),
            is_active=True, category=category,
        )
        masters_queryset = get_available_masters(service=other_service)
        assert master not in masters_queryset

    def test_active_services_count(self, master, service, service_inactive):
        """Аннотация active_services_count."""
        master.services.add(service_inactive)
        masters_queryset = get_available_masters()
        m = masters_queryset.get(pk=master.pk)
        assert m.active_services_count == 1


# ============================================================
# 7. utils.py — get_working_dates
# ============================================================

class TestGetWorkingDates:
    """Тесты get_working_dates."""

    def test_regular_week(self, master, master_schedule, next_monday):
        """Пн–Пт рабочие, Сб–Вс выходные."""
        # берём понедельник
        dates = get_working_dates(master, start_date=next_monday, days_ahead=7)
        assert next_monday.isoformat() in dates
        assert (next_monday + timedelta(days=4)).isoformat() in dates  # пятница
        assert (next_monday + timedelta(days=5)).isoformat() not in dates  # суббота
        assert (next_monday + timedelta(days=6)).isoformat() not in dates  # воскресенье

    def test_exception_day_off_excluded(self, master, master_schedule, next_monday):
        """Исключение-выходной → дата не в списке."""
        ScheduleException.objects.create(
            master=master, date=next_monday, is_working=False,
        )
        dates = get_working_dates(master, start_date=next_monday, days_ahead=1)
        assert next_monday.isoformat() not in dates

    def test_exception_special_hours_included(self, master, master_schedule, next_monday):
        """Исключение-особые часы → дата в списке (даже если выходной по расписанию)."""
        sunday = next_monday + timedelta(days=6)
        ScheduleException.objects.create(
            master=master, date=sunday, is_working=True,
            start_time=time(10, 0), end_time=time(14, 0),
        )
        dates = get_working_dates(master, start_date=sunday, days_ahead=1)
        assert sunday.isoformat() in dates

    def test_empty_schedule(self, master):
        """Нет расписания → пустой список."""
        dates = get_working_dates(master, start_date=timezone.localdate(), days_ahead=7)
        assert dates == []


# ============================================================
# 8. forms.py — ScheduleExceptionForm
# ============================================================

class TestScheduleExceptionForm:
    """Тесты ScheduleExceptionForm."""

    def test_valid(self, master, next_monday):
        """Валидные данные → форма валидна."""
        form = ScheduleExceptionForm(
            data={
                'date': next_monday.isoformat(),
                'is_working': True,
                'start_time': '10:00',
                'end_time': '18:00',
                'reason': 'Особые часы',
            },
            master=master,
        )
        assert form.is_valid(), form.errors

    def test_duplicate_date(self, master, next_monday):
        """Дубликат даты → ошибка."""
        ScheduleException.objects.create(
            master=master, date=next_monday, is_working=False,
        )
        form = ScheduleExceptionForm(
            data={
                'date': next_monday.isoformat(),
                'is_working': True,
                'start_time': '10:00',
                'end_time': '18:00',
            },
            master=master,
        )
        assert not form.is_valid()
        assert 'date' in form.errors

    def test_save_sets_master(self, master, next_monday):
        """save() устанавливает master."""
        form = ScheduleExceptionForm(
            data={
                'date': next_monday.isoformat(),
                'is_working': True,
                'start_time': '10:00',
                'end_time': '18:00',
            },
            master=master,
        )
        assert form.is_valid(), form.errors
        schedule_exception = form.save()
        assert schedule_exception.master == master


# ============================================================
# 9. views.py
# ============================================================

class TestMasterListView:
    """Тесты master_list_view."""

    def test_get(self, client, master, service):
        """GET → 200, мастер в контексте."""
        response = client.get(reverse('masters:master_list'))
        assert response.status_code == 200
        assert master in response.context['masters']


class TestMasterDetailView:
    """Тесты master_detail_view."""

    def _get_url(self, args: list | None = None):
        return reverse('masters:master_detail', args=args)

    def test_get(self, client, master, service):
        """GET → 200, мастер в контексте."""
        response = client.get(self._get_url(args=[master.pk]))
        assert response.status_code == 200
        assert response.context['master'] == master

    def test_404_inactive(self, client, master):
        """Неактивный мастер → 404."""
        master.is_active = False
        master.save()
        response = client.get(self._get_url(args=[master.pk]))
        assert response.status_code == 404

    def test_selected_service(self, client, master, service):
        """?service_id=... → выбранная услуга."""
        response = client.get(
            self._get_url(args=[master.pk]),
            {'service_id': service.pk},
        )
        assert response.context['selected_service'] == service

    def test_selected_date(self, client, master, service, next_monday):
        """?date=... → выбранная дата."""
        response = client.get(
            self._get_url(args=[master.pk]),
            {'date': next_monday.isoformat()},
        )
        assert response.context['selected_date'] == next_monday

    def test_slots_calculated(self, client, master, master_schedule, service, next_monday):
        """Слоты рассчитываются при service + date."""
        response = client.get(
            self._get_url(args=[master.pk]),
            {'service_id': service.pk, 'date': next_monday.isoformat()},
        )
        assert len(response.context['slots']) > 0

    def test_invalid_query_params_ignored(self, client, master):
        """Нечисловой service_id и битая date → 200, фолбэк на None и сегодня."""
        response = client.get(
            self._get_url(args=[master.pk]),
            {'service_id': 'not-a-number', 'date': 'bad-date'},
        )

        assert response.status_code == 200
        assert response.context['selected_service'] is None
        assert response.context['selected_date'] == timezone.localdate()


class TestMastersByServiceView:
    """Тесты masters_by_service_view."""

    def _get_url(self, args: list | None = None):
        return reverse('masters:masters_service', args=args)

    def test_get(self, client, master, service):
        """GET → 200, мастера в контексте."""
        response = client.get(self._get_url(args=[service.pk]))
        assert response.status_code == 200
        assert master in response.context['masters']

    def test_404_service(self, client):
        """Несуществующая услуга → 404."""
        response = client.get(self._get_url(args=[9999]))
        assert response.status_code == 404

    def test_return_url_default(self, client, master, service):
        """return_url по умолчанию → services:service_list."""
        response = client.get(self._get_url(args=[service.pk]))
        assert response.context['return_url'] == reverse('services:service_list')


class TestMasterScheduleView:
    """Тесты master_schedule_view."""

    def _get_url(self, args: list | None = None):
        return reverse('masters:master_schedule', args=args)

    def test_anonymous_redirect(self, client):
        """Аноним → редирект на login."""
        response = client.get(self._get_url())
        assert response.status_code == 302

    def test_master_get(self, client, master):
        """Мастер → 200, расписание в контексте."""
        client.force_login(master.user)
        response = client.get(self._get_url())
        assert response.status_code == 200
        assert 'schedules' in response.context

    def test_client_denied(self, client, client_user):
        """Клиент → 403."""
        client.force_login(client_user)
        response = client.get(self._get_url())
        assert response.status_code == 403

    def test_exception_dates_json(self, client, master, next_monday):
        """exception_dates_json в контексте."""
        ScheduleException.objects.create(
            master=master, date=next_monday, is_working=False,
        )
        client.force_login(master.user)
        response = client.get(self._get_url())
        assert next_monday.isoformat() in response.context['exception_dates_json']

    def test_invalid_date_param_ignored(self, client, master_user, master, next_monday):
        """Битая ?date=... → 200, selected_date сбрасывается в '', фильтр не применяется."""
        schedule_exception = ScheduleException.objects.create(master=master, date=next_monday, is_working=False)

        client.force_login(master_user)
        response = client.get(self._get_url(), {'date': 'not-a-date'})

        assert response.status_code == 200
        assert response.context['selected_date'] == ''
        assert list(response.context['exceptions']) == [schedule_exception]

    def test_filter_exceptions_by_type(self, client, master_user, master, next_monday):
        """?type=day_off и ?type=special_schedule → фильтрация по is_working."""
        day_off = ScheduleException.objects.create(master=master, date=next_monday, is_working=False)
        special = ScheduleException.objects.create(
            master=master, date=next_monday + timedelta(days=1), is_working=True
        )

        client.force_login(master_user)

        resp_off = client.get(self._get_url(), {'type': 'day_off'})
        assert list(resp_off.context['exceptions']) == [day_off]

        resp_special = client.get(self._get_url(), {'type': 'special_schedule'})
        assert list(resp_special.context['exceptions']) == [special]
