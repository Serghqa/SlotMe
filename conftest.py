import pytest

from datetime import time, timedelta
from django.contrib.auth import get_user_model
from django.test import RequestFactory
from django.utils import timezone

from apps.masters.models import Master, WorkSchedule
from apps.services.models import Category, Service

User = get_user_model()


@pytest.fixture
def category(db):
    return Category.objects.create(name='Стрижки', slug='hair', is_active=True)


@pytest.fixture
def service(db, category):
    return Service.objects.create(
        name='Стрижка модельная', description='', price=1000,
        duration=timedelta(minutes=60), is_active=True, category=category,
    )


@pytest.fixture
def master_user(db):
    return User.objects.create_user(
        email='master@test.com', first_name='Мастер',
        phone='+79990000001', password='testpass123',
    )


@pytest.fixture
def master(db, master_user, service):
    m = Master.objects.create(user=master_user, is_active=True)
    m.services.add(service)
    return m


@pytest.fixture
def master_schedule(db, master):
    for day in range(5):
        WorkSchedule.objects.create(
            master=master, day_of_week=day,
            start_time=time(10, 0), end_time=time(18, 0), is_working=True,
        )
    return master


@pytest.fixture
def client_user(db):
    return User.objects.create_user(
        email='client@test.com', first_name='Клиент',
        phone='+79990000002', password='testpass123',
    )


@pytest.fixture
def staff_user(db):
    return User.objects.create_user(
        email='staff@test.com', first_name='Админ',
        phone='+79990000003', password='testpass123', is_staff=True,
    )


@pytest.fixture
def superuser(db):
    return User.objects.create_superuser(
        email='super@test.com', first_name='Супер',
        phone='+79990000004', password='testpass123',
    )


@pytest.fixture
def next_monday():
    today = timezone.localdate()
    days_ahead = (7 - today.weekday()) % 7 or 7
    return today + timedelta(days=days_ahead)


@pytest.fixture
def rf():
    return RequestFactory()
