import pytest

from dataclasses import asdict, dataclass
from datetime import time, timedelta
from django.contrib.auth import get_user_model
from django.test import RequestFactory
from django.utils import timezone

from apps.masters.models import Master, WorkSchedule
from apps.services.models import Category, Service

User = get_user_model()


@dataclass(frozen=True)
class UserData:
    """Класс данных пользователя."""
    email: str
    first_name: str
    phone: str
    password: str
    is_staff: bool = False
    is_superuser: bool = False

    def as_dict(self) -> dict:
        """Словарь для create_user / create_superuser и POST-запросов."""
        return asdict(self)


@dataclass(frozen=True)
class GuestData:
    """Класс данных Гостя."""
    name: str
    phone: str

    def as_dict(self) -> dict:
        """Словарь для создания записи Гостя."""
        return asdict(self)


@pytest.fixture
def client_data() -> UserData:
    """Возвращает валидные данные для создания клиента."""
    return UserData(
        email='client@example.com',
        first_name='Client',
        phone='+79990000000',
        password='client12345',
    )


@pytest.fixture
def guest_data() -> GuestData:
    """Возвращает валидные данные для создания Гостя."""
    return GuestData(
        name='Гость',
        phone='+79990000010',
    )


@pytest.fixture
def master_data() -> UserData:
    """Возвращает валидные данные для создания мастера."""
    return UserData(
        email='master@example.com',
        first_name='Master',
        phone='+79990000001',
        password='master12345',
    )


@pytest.fixture
def admin_data() -> UserData:
    """Возвращает валидные данные для создания админа."""
    return UserData(
        email='admin@example.com',
        first_name='Admin',
        phone='+79990000002',
        password='admin12345',
        is_staff=True,
        is_superuser=False,
    )


@pytest.fixture
def superuser_data() -> UserData:
    """Возвращает валидные данные для создания суперпользователя."""
    return UserData(
        email='superuser@example.com',
        first_name='Superuser',
        phone='+79990000003',
        password='superuser12345',
        is_staff=True,
        is_superuser=True,
    )


@pytest.fixture
def category(db):
    """Активная категория."""
    return Category.objects.create(name='Активная категория', slug='active-category', is_active=True)


@pytest.fixture
def category_inactive(db):
    """Неактивная категория."""
    return Category.objects.create(name='Неактивная категория', slug='inactive-category', is_active=False)


@pytest.fixture
def service(db, category):
    """Активная услуга."""
    return Service.objects.create(
        name='Активная услуга', description='Описание активной услуги', price=1000,
        duration=timedelta(minutes=60), is_active=True, category=category,
    )


@pytest.fixture
def service_inactive(db, category):
    """Неактивная услуга."""
    return Service.objects.create(
        name='Неактивная услуга', description='Описание неактивной услуги', price=1000,
        duration=timedelta(minutes=60), is_active=False, category=category,
    )


@pytest.fixture
def master_user(db, master_data):
    """Создание пользователя-мастера."""
    return User.objects.create_user(**master_data.as_dict())


@pytest.fixture
def master(db, master_user, service):
    """Создание мастера и добавление ему активной услуги."""
    master = Master.objects.create(user=master_user, is_active=True)
    master.services.add(service)
    return master


@pytest.fixture
def master_schedule(db, master):
    """Создание графика работы мастера."""
    for day in range(5):
        WorkSchedule.objects.create(
            master=master, day_of_week=day,
            start_time=time(10, 0), end_time=time(18, 0), is_working=True,
        )
    return master


@pytest.fixture
def client_user(db, client_data):
    """Создание пользователя-клиента."""
    return User.objects.create_user(**client_data.as_dict())


@pytest.fixture
def admin_user(db, admin_data):
    """Создание пользователя-администратора."""
    return User.objects.create_user(**admin_data.as_dict())


@pytest.fixture
def superuser(db, superuser_data):
    """Создание суперпользователя."""
    return User.objects.create_superuser(**superuser_data.as_dict())


@pytest.fixture
def next_monday():
    """Возвращает дату следующего понедельника."""
    today = timezone.localdate()
    days_ahead = (7 - today.weekday()) % 7 or 7
    return today + timedelta(days=days_ahead)


@pytest.fixture
def next_monday_datetime(next_monday):
    """Возвращает datetime следующего понедельника в 10:00."""
    return timezone.make_aware(timezone.datetime.combine(next_monday, time(10, 0)))


@pytest.fixture
def rf():
    """Возвращает объект RequestFactory для тестов."""
    return RequestFactory()
