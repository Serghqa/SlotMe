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
        assert str(category) == 'Активная категория'

    def test_slug_unique(self, category):
        """slug уникален."""
        with pytest.raises(IntegrityError):
            Category.objects.create(name='Другая', slug=category.slug)


class TestService:
    """Тесты модели Service."""

    def test_str(self, service):
        """__str__ включает name, duration_display, price_display."""
        assert 'Активная услуга 01 ч. 00 мин. 1000 ₽' == str(service)

    def test_duration_display(self, service):
        """duration_display = 'HH ч. MM мин.'."""
        assert service.duration_display == '01 ч. 00 мин.'

    def test_duration_display_minutes(self, category):
        """duration_display для 90 минут → '01 ч. 30 мин.'."""
        service = Service.objects.create(
            name='Полтора часа', price=1000,
            duration=timedelta(minutes=90), is_active=True, category=category,
        )
        assert service.duration_display == '01 ч. 30 мин.'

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
        service = Service.objects.create(
            name='Дробная', price=Decimal('1000.50'),
            duration=timedelta(minutes=30), is_active=True, category=category,
        )
        assert service.price_display == '1000.50 ₽'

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

    def test_all_available(self, service, service_inactive, master):
        """Все активные услуги в активных категориях с активным мастером."""
        services = list(get_available_services())
        assert service in services
        assert service_inactive not in services

    def test_inactive_service_excluded(self, service, master):
        """Неактивная услуга не попадает."""
        service.is_active = False
        service.save()
        services_queryset = get_available_services()
        assert service not in services_queryset

    def test_inactive_category_excluded(self, service, master, category):
        """Услуга в неактивной категории не попадает."""
        category.is_active = False
        category.save()
        services_queryset = get_available_services()
        assert service not in services_queryset

    def test_no_master_excluded(self, service):
        """Услуга без активного мастера не попадает (master=None)."""
        services_queryset = get_available_services()
        assert service not in services_queryset

    def test_inactive_master_excluded(self, service, master):
        """Услуга с неактивным мастером не попадает."""
        master.is_active = False
        master.save()
        services_queryset = get_available_services()
        assert service not in services_queryset

    def test_for_master(self, category, service, master):
        """get_available_services(master) → услуги мастера."""
        other_service = Service.objects.create(
            name='Other service', description='', price=1000,
            duration=timedelta(minutes=60), is_active=True, category=category,
        )
        services = list(get_available_services(master=master))
        assert service in services
        assert other_service not in services


    def test_distinct(self, service, master, master_user):
        """Услуга с несколькими мастерами не дублируется."""
        from apps.masters.models import Master
        from django.contrib.auth import get_user_model
        User = get_user_model()
        other_master_user = User.objects.create_user(
            email='master2@test.com', first_name='Мастер2',
            phone='+79990000099', password='x',
        )
        other_master = Master.objects.create(user=other_master_user, is_active=True)
        other_master.services.add(service)
        services_queryset = get_available_services()
        assert services_queryset.filter(pk=service.pk).count() == 1


class TestFilterByCategorySlug:
    """Тесты filter_by_category_slug."""

    def test_no_slug(self, service, master):
        """Без slug → все услуги, categories_queryset — непустые."""
        services_queryset = get_available_services()
        result_queryset, categories_queryset, selected_category = filter_by_category_slug(services_queryset, None)
        assert selected_category is None
        assert service in result_queryset
        assert service.category in categories_queryset

    def test_valid_slug(self, category, service, master):
        """Валидный slug → фильтр по категории, но все непустые категории остаются в списке."""
        other_category = Category.objects.create(name='Другая', slug='other', is_active=True)
        other_service = Service.objects.create(
            name='Другая услуга', description='', price=1000,
            duration=timedelta(minutes=60), is_active=True, category=other_category,
        )
        master.services.add(other_service)
        services_queryset = get_available_services()
        result_queryset, categories_queryset, selected_category = filter_by_category_slug(services_queryset, category.slug)
        assert list(result_queryset) == [service]
        assert set(categories_queryset) == {category, other_category}
        assert selected_category == category

    def test_invalid_slug_fallback(self, service, master):
        """Невалидный slug → fallback (все услуги, selected_category=None)."""
        services_queryset = get_available_services()
        result_queryset, categories_queryset, selected_category = filter_by_category_slug(services_queryset, 'nonexistent')
        assert service in result_queryset
        assert selected_category is None

    def test_category_without_services(self, service, master):
        """Категория без услуг → selected_category установлен, result_queryset пустые."""
        empty_category = Category.objects.create(name='Пустая', slug='empty', is_active=True)
        services_queryset = get_available_services()
        result_queryset, categories_queryset, selected_category = filter_by_category_slug(services_queryset, empty_category.slug)
        assert selected_category == empty_category
        assert list(result_queryset) == []
        assert set(categories_queryset) == {service.category}

    def test_categories_only_non_empty(self, service, master):
        """categories содержит только категории с услугами."""
        empty_category = Category.objects.create(name='Пустая', slug='empty', is_active=True)
        services_queryset = get_available_services()
        _, categories_queryset, _ = filter_by_category_slug(services_queryset, None)
        category_list = list(categories_queryset)
        assert service.category in category_list
        assert empty_category not in category_list

    def test_inactive_category_slug_ignored(self, category_inactive, service, master):
        """Неактивная категория → fallback и не попадает в categories_queryset."""
        Service.objects.create(
            name='Услуга неактивной категории', description='', price=1000,
            duration=timedelta(minutes=60), is_active=True, category=category_inactive,
        )
        services_queryset = get_available_services()
        result_queryset, categories_queryset, selected_category = filter_by_category_slug(
            services_queryset, category_inactive.slug
        )

        assert selected_category is None
        assert service in result_queryset
        assert category_inactive not in categories_queryset


# ============================================================
# 3. views.py — service_list_view, services_by_master_view
# ============================================================

class TestServiceListView:
    """Тесты service_list_view."""

    def _get_url(self, args: list | None = None):
        return reverse('services:service_list', args=args)

    def test_get(self, client, service, service_inactive, master):
        """GET → 200, услуга в контексте."""
        response = client.get(self._get_url())
        assert response.status_code == 200
        assert service in response.context['services']
        assert service_inactive not in response.context['services']

    def test_filter_by_category(self, client, service, category, master):
        """?category=active-category → фильтр по категории."""
        response = client.get(self._get_url(), {'category': category.slug})
        assert response.status_code == 200
        assert response.context['selected_category'] == service.category

    def test_filter_invalid_category_fallback(self, client, service, category_inactive, master):
        """?category=nonexistent → fallback (все услуги)."""
        response = client.get(self._get_url(), {'category': category_inactive.slug})
        assert response.status_code == 200
        assert response.context['selected_category'] is None
        assert service in response.context['services']


class TestServicesByMasterView:
    """Тесты services_by_master_view."""

    def _get_url(self, args: list | None = None):
        return reverse('services:master_services', args=args)

    def test_get(self, client, service, service_inactive, master):
        """GET → 200, услуги мастера в контексте."""
        response = client.get(self._get_url(args=[master.pk]))
        assert response.status_code == 200
        assert service in response.context['services']
        assert service_inactive not in response.context['services']
        assert response.context['master'] == master

    def test_master_not_found(self, client):
        """Несуществующий мастер → 404."""
        response = client.get(self._get_url(args=[9999]))
        assert response.status_code == 404

    def test_inactive_master_404(self, client, service, master):
        """Неактивный мастер → 404."""
        master.is_active = False
        master.save()
        response = client.get(self._get_url(args=[master.pk]))
        assert response.status_code == 404

    def test_filter_by_category(self, client, category, service, master):
        """?category=active-category → фильтр по категории."""
        response = client.get(
            self._get_url(args=[master.pk]),
            {'category': category.slug},
        )
        assert response.status_code == 200
        assert response.context['selected_category'] == service.category

    def test_return_url_default(self, client, service, master):
        """return_url по умолчанию → masters:master_list."""
        response = client.get(self._get_url(args=[master.pk]))
        assert response.context['return_url'] == reverse('masters:master_list')

    def test_return_url_from_query(self, client, service, master):
        """return_url из ?return_url=... → сохраняется."""
        response = client.get(
            self._get_url(args=[master.pk]),
            {'return_url': '/custom/'},
        )
        assert response.context['return_url'] == '/custom/'
