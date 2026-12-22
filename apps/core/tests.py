import pytest
from datetime import datetime, time, timedelta
from django.utils import timezone
from django.core.paginator import Paginator
from django.http import QueryDict
from django.test import RequestFactory
from django.urls import reverse
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied

from apps.appointments.models import Appointment
from apps.masters.models import ScheduleException
from apps.services.models import Service
from apps.core.utils import (
    _is_safe_url,
    _get_label_by_url,
    get_return_url,
    get_next_url,
    get_return_url_and_label,
    get_url_with_params,
    get_paginated_page,
    add_error,
)
from apps.core.decorators import (
    master_required,
    admin_required,
    client_required,
    guest_only,
)
from apps.core.choices import StatusChoices, WeekdaysChoices
from apps.core.services import get_available_slots, _is_overlapping, SLOT_STEP

pytestmark = pytest.mark.django_db


@pytest.fixture
def rf():
    return RequestFactory()


def _dt(date, hour, minute=0):
    """Aware datetime для даты + времени в локальной TZ."""
    naive = datetime.combine(date, time(hour, minute))
    return timezone.make_aware(naive, timezone.get_current_timezone())


# ============================================================
# 1. _is_safe_url — защита от Open Redirect
# ============================================================

class TestIsSafeUrl:
    """Тесты _is_safe_url (защита от Open Redirect)."""

    def test_relative_url_safe(self, rf):
        """Относительный URL — безопасен."""
        request = rf.get('/')
        assert _is_safe_url(request, '/profile/') is True

    def test_empty_url_unsafe(self, rf):
        """Пустой URL / None — небезопасен."""
        request = rf.get('/')
        assert _is_safe_url(request, '') is False
        assert _is_safe_url(request, None) is False

    def test_external_url_unsafe(self, rf):
        """Внешний URL (evil.com) — небезопасен."""
        request = rf.get('/')
        assert _is_safe_url(request, 'https://evil.com/') is False

    def test_same_host_safe(self, rf):
        """URL на тот же хост — безопасен."""
        request = rf.get('/', HTTP_HOST='testserver')
        assert _is_safe_url(request, 'http://testserver/profile/') is True

    def test_https_required_on_secure(self, rf):
        """На HTTPS — http URL небезопасен."""
        request = rf.get('/', secure=True)
        assert _is_safe_url(request, 'http://testserver/profile/') is False


# ============================================================
# 2. _get_label_by_url
# ============================================================

class TestGetLabelByUrl:
    """Тесты _get_label_by_url (LABEL_MAP)."""

    def test_known_url(self):
        """Известный URL → label из LABEL_MAP."""
        url = reverse('users:profile')
        assert _get_label_by_url(url) == 'Отмена'

    def test_known_masters_url(self):
        """masters:master_list → 'Назад к мастерам'."""
        url = reverse('masters:master_list')
        assert _get_label_by_url(url) == 'Назад к мастерам'

    def test_unknown_url_fallback(self):
        """Неизвестный URL → 'Назад'."""
        assert _get_label_by_url('/unknown-path/') == 'Назад'

    def test_custom_fallback(self):
        """Кастомный fallback."""
        assert _get_label_by_url('/unknown/', fallback='Туда') == 'Туда'


# ============================================================
# 3. get_return_url / get_next_url
# ============================================================

class TestGetReturnUrl:
    """Тесты get_return_url."""

    def test_from_return_url(self, rf):
        """return_url из GET → возвращается."""
        request = rf.get('/', {'return_url': '/custom/'})
        assert get_return_url(request, '/default/') == '/custom/'

    def test_from_next(self, rf):
        """next из GET → возвращается (если return_url нет)."""
        request = rf.get('/', {'next': '/next/'})
        assert get_return_url(request, '/default/') == '/next/'

    def test_return_url_priority(self, rf):
        """return_url приоритетнее next."""
        request = rf.get('/', {'return_url': '/ret/', 'next': '/next/'})
        assert get_return_url(request, '/default/') == '/ret/'

    def test_unsafe_return_url_fallback(self, rf):
        """Небезопасный return_url → default."""
        request = rf.get('/', {'return_url': 'https://evil.com/'})
        assert get_return_url(request, '/default/') == '/default/'

    def test_no_params_fallback(self, rf):
        """Нет параметров → default."""
        request = rf.get('/')
        assert get_return_url(request, '/default/') == '/default/'


class TestGetNextUrl:
    """Тесты get_next_url."""

    def test_from_post(self, rf):
        """next из POST → возвращается."""
        request = rf.post('/', {'next': '/after/'})
        assert get_next_url(request, '/default/') == '/after/'

    def test_from_get(self, rf):
        """next из GET → возвращается."""
        request = rf.get('/', {'next': '/after/'})
        assert get_next_url(request, '/default/') == '/after/'

    def test_post_priority(self, rf):
        """next из POST приоритетнее GET."""
        request = rf.post('/?next=/get/', {'next': '/post/'})
        assert get_next_url(request, '/default/') == '/post/'

    def test_unsafe_next_fallback(self, rf):
        """Небезопасный next → default."""
        request = rf.post('/', {'next': 'https://evil.com/'})
        assert get_next_url(request, '/default/') == '/default/'

    def test_no_next_fallback(self, rf):
        """Нет next → default."""
        request = rf.get('/')
        assert get_next_url(request, '/default/') == '/default/'


# ============================================================
# 4. get_return_url_and_label
# ============================================================

class TestGetReturnUrlAndLabel:
    """Тесты get_return_url_and_label."""

    def test_return_url_with_label_from_map(self, rf):
        """return_url → label из LABEL_MAP."""
        request = rf.get('/', {'return_url': reverse('users:profile')})
        url, label = get_return_url_and_label(request, reverse('masters:master_list'))
        assert url == reverse('users:profile')
        assert label == 'Отмена'

    def test_default_url_with_default_label(self, rf):
        """default_url + default_label → default_label."""
        request = rf.get('/')
        url, label = get_return_url_and_label(
            request, reverse('masters:master_list'), default_label='Мой лейбл'
        )
        assert url == reverse('masters:master_list')
        assert label == 'Мой лейбл'

    def test_default_url_label_from_map(self, rf):
        """default_url без default_label → label из LABEL_MAP."""
        request = rf.get('/')
        url, label = get_return_url_and_label(
            request, reverse('masters:master_list')
        )
        assert url == reverse('masters:master_list')
        assert label == 'Назад к мастерам'

    def test_unknown_url_fallback_label(self, rf):
        """Неизвестный URL → 'Назад'."""
        request = rf.get('/', {'return_url': '/unknown-path/'})
        url, label = get_return_url_and_label(request, '/default/')
        assert url == '/unknown-path/'
        assert label == 'Назад'


# ============================================================
# 5. get_url_with_params
# ============================================================

class TestGetUrlWithParams:
    """Тесты get_url_with_params."""

    def test_no_params(self):
        """Без параметров → базовый URL."""
        url = get_url_with_params('masters:master_list')
        assert url == reverse('masters:master_list')

    def test_with_params(self):
        """С параметрами → URL с query."""
        url = get_url_with_params('masters:master_detail', {'master_id': 1}, service_id=5)
        assert 'service_id=5' in url

    def test_none_and_empty_filtered(self):
        """None/'' — не добавляются."""
        url = get_url_with_params('masters:master_list', date=None, service_id='')
        assert url == reverse('masters:master_list')

    def test_url_kwargs(self):
        """url_kwargs → позиционные аргументы reverse."""
        url = get_url_with_params('masters:master_detail', {'master_id': 42})
        assert reverse('masters:master_detail', args=[42]) in url


# ============================================================
# 6. get_paginated_page
# ============================================================

class TestGetPaginatedPage:
    """Тесты get_paginated_page."""

    def test_valid_page(self):
        """Валидный номер страницы."""
        qs = list(range(25))
        page = get_paginated_page(qs, 2, per_page=10)
        assert page.number == 2
        assert len(page) == 10

    def test_none_page(self):
        """None → страница 1."""
        qs = list(range(25))
        page = get_paginated_page(qs, None, per_page=10)
        assert page.number == 1

    def test_empty_string_page(self):
        """'' → страница 1."""
        qs = list(range(25))
        page = get_paginated_page(qs, '', per_page=10)
        assert page.number == 1

    def test_invalid_page_not_integer(self):
        """Нечисловая страница → страница 1."""
        qs = list(range(25))
        page = get_paginated_page(qs, 'abc', per_page=10)
        assert page.number == 1

    def test_page_too_large(self):
        """Страница больше максимума → последняя."""
        qs = list(range(25))
        page = get_paginated_page(qs, 999, per_page=10)
        assert page.number == page.paginator.num_pages

    def test_empty_queryset(self):
        """Пустой queryset → страница 1."""
        page = get_paginated_page([], 1, per_page=10)
        assert page.number == 1


# ============================================================
# 7. add_error
# ============================================================

class TestAddError:
    """Тесты add_error."""

    def test_add_new_field(self):
        """Новое поле → список с одним сообщением."""
        errors = {}
        add_error(errors, 'field', 'Ошибка')
        assert errors == {'field': ['Ошибка']}

    def test_add_to_existing_field(self):
        """Существующее поле → сообщение добавляется."""
        errors = {'field': ['Первая']}
        add_error(errors, 'field', 'Вторая')
        assert errors == {'field': ['Первая', 'Вторая']}

    def test_multiple_fields(self):
        """Разные поля → разные списки."""
        errors = {}
        add_error(errors, 'field1', 'Ошибка 1')
        add_error(errors, 'field2', 'Ошибка 2')
        assert errors == {'field1': ['Ошибка 1'], 'field2': ['Ошибка 2']}


# ============================================================
# 8. templatetags/url_tags.py
# ============================================================

class TestParamReplace:
    """Тесты param_replace."""

    def test_replace_param(self, rf):
        """Замена существующего параметра."""
        from apps.core.templatetags.url_tags import param_replace
        request = rf.get('/', {'page': '1', 'status': 'booked'})
        context = {'request': request}
        result = param_replace(context, page='2')
        assert 'page=2' in result
        assert 'status=booked' in result

    def test_add_new_param(self, rf):
        """Добавление нового параметра."""
        from apps.core.templatetags.url_tags import param_replace
        request = rf.get('/', {'page': '1'})
        context = {'request': request}
        result = param_replace(context, status='booked')
        assert 'status=booked' in result
        assert 'page=1' in result

    def test_remove_param_with_none(self, rf):
        """None → параметр удаляется."""
        from apps.core.templatetags.url_tags import param_replace
        request = rf.get('/', {'page': '1', 'status': 'booked'})
        context = {'request': request}
        result = param_replace(context, status=None)
        assert 'status' not in result
        assert 'page=1' in result

    def test_remove_param_with_empty(self, rf):
        """'' → параметр удаляется."""
        from apps.core.templatetags.url_tags import param_replace
        request = rf.get('/', {'page': '1', 'status': 'booked'})
        context = {'request': request}
        result = param_replace(context, status='')
        assert 'status' not in result


class TestNavDeeper:
    """Тесты nav_deeper."""

    def test_with_request(self, rf):
        """nav_deeper → ссылка с return_url."""
        from apps.core.templatetags.url_tags import nav_deeper
        request = rf.get('/masters/?page=2&category=hair')
        context = {'request': request}
        url = nav_deeper(context, 'masters:master_detail', 1)
        assert reverse('masters:master_detail', args=[1]) in url
        assert 'return_url=' in url

    def test_without_request(self):
        """nav_deeper без request → базовый URL."""
        from apps.core.templatetags.url_tags import nav_deeper
        url = nav_deeper({}, 'masters:master_list')
        assert url == reverse('masters:master_list')

    def test_encodes_full_path(self, rf):
        """return_url — encoded full_path."""
        from apps.core.templatetags.url_tags import nav_deeper
        request = rf.get('/masters/?page=2')
        context = {'request': request}
        url = nav_deeper(context, 'masters:master_detail', 1)
        # full_path закодирован
        assert 'return_url=' in url


class TestNavSibling:
    """Тесты nav_sibling."""

    def test_propagates_return_url(self, rf):
        """nav_sibling → пробрасывает return_url."""
        from apps.core.templatetags.url_tags import nav_sibling
        request = rf.get('/', {'return_url': '/custom/'})
        context = {'request': request}
        url = nav_sibling(context, 'masters:master_list')
        assert 'return_url=' in url

    def test_without_return_url(self, rf):
        """nav_sibling без return_url → базовый URL."""
        from apps.core.templatetags.url_tags import nav_sibling
        request = rf.get('/')
        context = {'request': request}
        url = nav_sibling(context, 'masters:master_list')
        assert url == reverse('masters:master_list')


# ============================================================
# 9. decorators.py
# ============================================================

class TestDecorators:
    """Тесты декораторов доступа."""

    def test_master_required_ok(self, rf, master):
        """master_required → мастер проходит."""
        request = rf.get('/')
        request.user = master.user
        view = lambda r: 'ok'
        wrapped = master_required(view)
        assert wrapped(request) == 'ok'

    def test_master_required_denied(self, rf, client_user):
        """master_required → клиент получает PermissionDenied."""
        request = rf.get('/')
        request.user = client_user
        view = lambda r: 'ok'
        wrapped = master_required(view)
        with pytest.raises(PermissionDenied):
            wrapped(request)

    def test_admin_required_ok(self, rf, staff_user):
        """admin_required → staff проходит."""
        request = rf.get('/')
        request.user = staff_user
        view = lambda r: 'ok'
        wrapped = admin_required(view)
        assert wrapped(request) == 'ok'

    def test_admin_required_denied(self, rf, client_user):
        """admin_required → клиент получает PermissionDenied."""
        request = rf.get('/')
        request.user = client_user
        view = lambda r: 'ok'
        wrapped = admin_required(view)
        with pytest.raises(PermissionDenied):
            wrapped(request)

    def test_client_required_ok(self, rf, client_user):
        """client_required → клиент проходит."""
        request = rf.get('/')
        request.user = client_user
        view = lambda r: 'ok'
        wrapped = client_required(view)
        assert wrapped(request) == 'ok'

    def test_client_required_denied(self, rf, master):
        """client_required → мастер получает PermissionDenied."""
        request = rf.get('/')
        request.user = master.user
        view = lambda r: 'ok'
        wrapped = client_required(view)
        with pytest.raises(PermissionDenied):
            wrapped(request)

    def test_guest_only_ok(self, rf):
        """guest_only → аноним проходит."""
        request = rf.get('/')
        request.user = AnonymousUser()
        view = lambda r: 'ok'
        wrapped = guest_only(view)
        assert wrapped(request) == 'ok'

    def test_guest_only_denied(self, rf, client_user):
        """guest_only → авторизованный получает PermissionDenied."""
        request = rf.get('/')
        request.user = client_user
        view = lambda r: 'ok'
        wrapped = guest_only(view)
        with pytest.raises(PermissionDenied):
            wrapped(request)


# ============================================================
# 10. choices.py
# ============================================================

class TestChoices:
    """Тесты choices."""

    def test_status_choices_values(self):
        """StatusChoices — значения."""
        assert StatusChoices.BOOKED == 'booked'
        assert StatusChoices.COMPLETED == 'completed'
        assert StatusChoices.CANCELLED == 'cancelled'
        assert StatusChoices.NO_SHOW == 'no_show'

    def test_status_choices_labels(self):
        """StatusChoices — labels."""
        assert StatusChoices.BOOKED.label == 'Забронирована'

    def test_weekdays_choices(self):
        """WeekdaysChoices — значения."""
        assert WeekdaysChoices.MONDAY == 0
        assert WeekdaysChoices.SUNDAY == 6
        assert WeekdaysChoices.MONDAY.label == 'Понедельник'


class TestIsOverlapping:
    """Тесты _is_overlapping."""

    def test_no_overlap(self):
        """Интервалы не пересекаются."""
        busy = [(_dt(timezone.localdate(), 12, 0), _dt(timezone.localdate(), 13, 0))]
        assert _is_overlapping(
            _dt(timezone.localdate(), 10, 0),
            _dt(timezone.localdate(), 11, 0),
            busy,
        ) is False

    def test_overlap_start(self):
        """Начало пересекает."""
        busy = [(_dt(timezone.localdate(), 10, 0), _dt(timezone.localdate(), 11, 0))]
        assert _is_overlapping(
            _dt(timezone.localdate(), 10, 30),
            _dt(timezone.localdate(), 11, 30),
            busy,
        ) is True

    def test_overlap_end(self):
        """Конец пересекает."""
        busy = [(_dt(timezone.localdate(), 12, 0), _dt(timezone.localdate(), 13, 0))]
        assert _is_overlapping(
            _dt(timezone.localdate(), 11, 30),
            _dt(timezone.localdate(), 12, 30),
            busy,
        ) is True

    def test_touching_edges_no_overlap(self):
        """Касание границ — не пересечение."""
        busy = [(_dt(timezone.localdate(), 11, 0), _dt(timezone.localdate(), 12, 0))]
        assert _is_overlapping(
            _dt(timezone.localdate(), 10, 0),
            _dt(timezone.localdate(), 11, 0),
            busy,
        ) is False

    def test_empty_busy(self):
        """Пустой список занятых — не пересекает."""
        assert _is_overlapping(
            _dt(timezone.localdate(), 10, 0),
            _dt(timezone.localdate(), 11, 0),
            [],
        ) is False


# ============================================================
# 11. services.py — get_available_slots, _is_overlapping
# ============================================================

class TestGetAvailableSlots:
    """Тесты get_available_slots."""

    def test_regular_day(self, master, master_schedule, service, next_monday):
        """Обычный день — слоты с шагом 30 мин."""
        error, slots = get_available_slots(master, next_monday, service)
        assert error is None
        assert len(slots) > 0
        assert time(10, 0) in slots
        assert time(17, 0) in slots  # 17:00 + 60 = 18:00 — последний
        assert time(17, 30) not in slots  # 17:30 + 60 = 18:30 > 18:00

    def test_weekend_no_schedule(self, master, master_schedule, service, next_monday):
        """Выходной (нет расписания) → ошибка, []."""
        sunday = next_monday + timedelta(days=6)
        error, slots = get_available_slots(master, sunday, service)
        assert error is not None
        assert slots == []

    def test_exception_day_off(self, master, master_schedule, service, next_monday):
        """Исключение-выходной → ошибка, []."""
        ScheduleException.objects.create(
            master=master, date=next_monday, is_working=False, reason='Отпуск'
        )
        error, slots = get_available_slots(master, next_monday, service)
        assert error is not None
        assert 'выходной' in error.lower()
        assert slots == []

    def test_exception_special_hours(self, master, master_schedule, service, next_monday):
        """Исключение-особые часы → слоты в пределах интервала."""
        ScheduleException.objects.create(
            master=master, date=next_monday,
            is_working=True, start_time=time(12, 0), end_time=time(15, 0),
        )
        error, slots = get_available_slots(master, next_monday, service)
        assert error is None
        assert time(10, 0) not in slots
        assert time(12, 0) in slots
        assert time(14, 0) in slots
        assert time(15, 0) not in slots  # 15:00 + 60 = 16:00 > 15:00

    def test_exception_no_times(self, master, master_schedule, service, next_monday):
        """Исключение is_working=True без времени → ошибка."""
        ScheduleException.objects.create(
            master=master, date=next_monday, is_working=True,
        )
        error, slots = get_available_slots(master, next_monday, service)
        assert error is not None
        assert slots == []

    def test_busy_slot_excluded(self, master, master_schedule, service, client_user, next_monday):
        """Занятый слот исключается."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 12, 0),
            end_datetime=_dt(next_monday, 13, 0),
            status=StatusChoices.BOOKED,
        )
        error, slots = get_available_slots(master, next_monday, service)
        assert time(12, 0) not in slots
        assert time(11, 30) not in slots  # 11:30 + 60 = 12:30 — пересекает
        assert time(13, 0) in slots

    def test_cancelled_not_blocking(self, master, master_schedule, service, client_user, next_monday):
        """Отменённая запись не блокирует слот."""
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=_dt(next_monday, 12, 0),
            end_datetime=_dt(next_monday, 13, 0),
            status=StatusChoices.CANCELLED,
        )
        error, slots = get_available_slots(master, next_monday, service)
        assert time(12, 0) in slots

    def test_today_past_slots_excluded(self, master, master_schedule, service):
        """Сегодня слоты в прошлом не возвращаются."""
        today = timezone.localdate()
        now = timezone.localtime()
        # если сегодня рабочий день (Пн–Пт) и время до 18:00
        if today.weekday() < 5 and now.time() < time(18, 0):
            error, slots = get_available_slots(master, today, service)
            if error is None:
                for slot in slots:
                    assert slot >= now.time().replace(second=0, microsecond=0)

    def test_service_duration_90(self, master, master_schedule, category, next_monday):
        """Услуга 90 мин — меньше слотов."""
        s = Service.objects.create(
            name='Полтора часа', price=1000,
            duration=timedelta(minutes=90), is_active=True, category=category,
        )
        master.services.add(s)
        error, slots = get_available_slots(master, next_monday, s)
        assert error is None
        assert time(10, 0) in slots
        assert time(16, 30) in slots  # 16:30 + 90 = 18:00 — последний
        assert time(17, 0) not in slots  # 17:00 + 90 = 18:30 > 18:00

    def test_service_duration_30(self, master, master_schedule, category, next_monday):
        """Услуга 30 мин — больше слотов."""
        s = Service.objects.create(
            name='30 мин', price=500,
            duration=timedelta(minutes=30), is_active=True, category=category,
        )
        master.services.add(s)
        error, slots = get_available_slots(master, next_monday, s)
        assert error is None
        assert time(10, 0) in slots
        assert time(17, 30) in slots  # 17:30 + 30 = 18:00 — последний

    def test_slot_step_constant(self):
        """SLOT_STEP = 30."""
        assert SLOT_STEP == 30
