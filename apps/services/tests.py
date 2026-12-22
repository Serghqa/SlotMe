import pytest
from datetime import timedelta
from decimal import Decimal
from django.db import IntegrityError
from django.urls import reverse

from apps.services.models import Service, Category
from apps.services.utils import get_available_services, filter_by_category_slug

pytestmark = pytest.mark.django_db


# ============================================================
# 1. models.py — Category, Service
# ============================================================

class TestCategory:
    """Тесты модели Category."""

    def test_str(self, category):
        """__str__ возвращает name."""
        assert str(category) == 'Стрижки'

    def test_slug_unique(self, category):
        """slug уникален."""
        with pytest.raises(IntegrityError):
            Category.objects.create(name='Другая', slug=category.slug)


class TestService:
    """Тесты модели Service."""

    def test_str(self, service):
        """__str__ включает name, duration_display, price_display."""
        s = str(service)
        assert 'Стрижка модельная 01 ч. 00 мин. 1000 ₽' == s

    def test_duration_display(self, service):
        """duration_display = 'HH ч. MM мин.'."""
        assert service.duration_display == '01 ч. 00 мин.'

    def test_duration_display_minutes(self, category):
        """duration_display для 90 минут → '01 ч. 30 мин.'."""
        s = Service.objects.create(
            name='Полтора часа', price=1000,
            duration=timedelta(minutes=90), is_active=True, category=category,
        )
        assert s.duration_display == '01 ч. 30 мин.'

    def test_get_hours_and_minutes(self, service):
        """get_hours_and_minutes → (1, 0)."""
        hours, minutes = service.get_hours_and_minutes()
        assert hours == 1
        assert minutes == 0

    def test_price_display_integer(self, service):
        """price_display для целой цены → '1000 ₽'."""
        assert service.price_display == '1000 ₽'

    def test_price_display_decimal(self, category):
        """price_display для дробной цены → '1000.50 ₽'."""
        s = Service.objects.create(
            name='Дробная', price=Decimal('1000.50'),
            duration=timedelta(minutes=30), is_active=True, category=category,
        )
        assert s.price_display == '1000.50 ₽'

    def test_duration_positive_constraint(self, category):
        """duration > 0 (CheckConstraint) → IntegrityError при 0."""
        with pytest.raises(IntegrityError):
            Service.objects.create(
                name='Ноль', price=100,
                duration=timedelta(minutes=0), is_active=True, category=category,
            )

    def test_price_non_negative_constraint(self, category):
        """price >= 0 (CheckConstraint) → IntegrityError при отрицательной."""
        with pytest.raises(IntegrityError):
            Service.objects.create(
                name='Отрицательная', price=-100,
                duration=timedelta(minutes=30), is_active=True, category=category,
            )

    def test_ordering_by_name(self, category):
        """ordering = ['name']."""
        Service.objects.create(
            name='Яблоко', price=100, duration=timedelta(minutes=30),
            is_active=True, category=category,
        )
        Service.objects.create(
            name='Апельсин', price=100, duration=timedelta(minutes=30),
            is_active=True, category=category,
        )
        names = list(Service.objects.values_list('name', flat=True))
        assert names == ['Апельсин', 'Яблоко']


# ============================================================
# 2. utils.py — get_available_services, filter_by_category_slug
# ============================================================

class TestGetAvailableServices:
    """Тесты get_available_services."""

    def test_all_available(self, service, master):
        """Все активные услуги в активных категориях с активным мастером."""
        qs = get_available_services()
        assert service in qs

    def test_inactive_service_excluded(self, service, master):
        """Неактивная услуга не попадает."""
        service.is_active = False
        service.save()
        qs = get_available_services()
        assert service not in qs

    def test_inactive_category_excluded(self, service, master, category):
        """Услуга в неактивной категории не попадает."""
        category.is_active = False
        category.save()
        qs = get_available_services()
        assert service not in qs

    def test_no_master_excluded(self, service):
        """Услуга без активного мастера не попадает (master=None)."""
        qs = get_available_services()
        assert service not in qs

    def test_inactive_master_excluded(self, service, master):
        """Услуга с неактивным мастером не попадает."""
        master.is_active = False
        master.save()
        qs = get_available_services()
        assert service not in qs

    def test_for_master(self, service, master):
        """get_available_services(master) → услуги мастера."""
        qs = get_available_services(master=master)
        assert service in qs

    def test_for_master_with_category(self, service, master):
        """with_category=True → select_related('category')."""
        qs = get_available_services(master=master, with_category=True)
        assert service in qs

    def test_for_master_without_category(self, service, master):
        """with_category=False → без select_related."""
        qs = get_available_services(master=master, with_category=False)
        assert service in qs

    def test_distinct(self, service, master, master_user):
        """Услуга с несколькими мастерами не дублируется."""
        from apps.masters.models import Master
        from django.contrib.auth import get_user_model
        User = get_user_model()
        user2 = User.objects.create_user(
            email='master2@test.com', first_name='Мастер2',
            phone='+79990000099', password='x',
        )
        master2 = Master.objects.create(user=user2, is_active=True)
        master2.services.add(service)
        qs = get_available_services()
        assert qs.filter(pk=service.pk).count() == 1


class TestFilterByCategorySlug:
    """Тесты filter_by_category_slug."""

    def test_no_slug(self, service, master):
        """Без slug → все услуги, categories — непустые."""
        qs = get_available_services()
        result_qs, categories, selected = filter_by_category_slug(qs, None)
        assert service in result_qs
        assert selected is None
        assert service.category in categories

    def test_valid_slug(self, service, master):
        """Валидный slug → фильтр по категории."""
        qs = get_available_services()
        result_qs, categories, selected = filter_by_category_slug(qs, 'hair')
        assert service in result_qs
        assert selected == service.category

    def test_invalid_slug_fallback(self, service, master):
        """Невалидный slug → fallback (все услуги, selected=None)."""
        qs = get_available_services()
        result_qs, categories, selected = filter_by_category_slug(qs, 'nonexistent')
        assert service in result_qs
        assert selected is None

    def test_category_without_services(self, service, master):
        """Категория без услуг → selected установлен, qs пуст."""
        empty_cat = Category.objects.create(name='Пустая', slug='empty', is_active=True)
        qs = get_available_services()
        result_qs, categories, selected = filter_by_category_slug(qs, 'empty')
        assert selected == empty_cat
        assert list(result_qs) == []

    def test_categories_only_non_empty(self, service, master):
        """categories содержит только категории с услугами."""
        empty_cat = Category.objects.create(name='Пустая', slug='empty', is_active=True)
        qs = get_available_services()
        _, categories, _ = filter_by_category_slug(qs, None)
        assert service.category in categories
        assert empty_cat not in categories


# ============================================================
# 3. views.py — service_list_view, services_by_master_view
# ============================================================

class TestServiceListView:
    """Тесты service_list_view."""

    def test_get(self, client, service, master):
        """GET → 200, услуга в контексте."""
        response = client.get(reverse('services:service_list'))
        assert response.status_code == 200
        assert service in response.context['services']

    def test_filter_by_category(self, client, service, master):
        """?category=hair → фильтр по категории."""
        response = client.get(reverse('services:service_list') + '?category=hair')
        assert response.status_code == 200
        assert response.context['selected_category'] == service.category

    def test_filter_invalid_category_fallback(self, client, service, master):
        """?category=nonexistent → fallback (все услуги)."""
        response = client.get(reverse('services:service_list') + '?category=nonexistent')
        assert response.status_code == 200
        assert response.context['selected_category'] is None
        assert service in response.context['services']


class TestServicesByMasterView:
    """Тесты services_by_master_view."""

    def test_get(self, client, service, master):
        """GET → 200, услуги мастера в контексте."""
        response = client.get(reverse('services:master_services', args=[master.pk]))
        assert response.status_code == 200
        assert service in response.context['services']
        assert response.context['master'] == master

    def test_master_not_found(self, client):
        """Несуществующий мастер → 404."""
        response = client.get(reverse('services:master_services', args=[999999]))
        assert response.status_code == 404

    def test_inactive_master_404(self, client, service, master):
        """Неактивный мастер → 404."""
        master.is_active = False
        master.save()
        response = client.get(reverse('services:master_services', args=[master.pk]))
        assert response.status_code == 404

    def test_filter_by_category(self, client, service, master):
        """?category=hair → фильтр по категории."""
        response = client.get(
            reverse('services:master_services', args=[master.pk]) + '?category=hair'
        )
        assert response.status_code == 200
        assert response.context['selected_category'] == service.category

    def test_return_url_default(self, client, service, master):
        """return_url по умолчанию → masters:master_list."""
        response = client.get(reverse('services:master_services', args=[master.pk]))
        assert response.context['return_url'] == reverse('masters:master_list')

    def test_return_url_from_query(self, client, service, master):
        """return_url из ?return_url=... → сохраняется."""
        response = client.get(
            reverse('services:master_services', args=[master.pk]) + '?return_url=/custom/'
        )
        assert response.context['return_url'] == '/custom/'
