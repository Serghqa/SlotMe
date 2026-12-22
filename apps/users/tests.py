import pytest
from datetime import datetime, time
from django.contrib.auth import get_user_model, authenticate
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.urls import reverse
from django.utils import timezone

from apps.users.forms import (
    RegistrationForm,
    LoginForm,
    ProfileEditForm,
    AdminUserChangeForm,
)
from apps.users.utils import (
    make_email_change_token,
    parse_email_change_token,
)
from apps.users.backend import EmailAuthBackend

User = get_user_model()
pytestmark = pytest.mark.django_db


# ============================================================
# 1. models.py — CustomUserManager, User, свойства
# ============================================================

class TestCustomUserManager:
    """Тесты CustomUserManager (create_user, create_superuser)."""

    def test_create_user(self):
        """create_user создаёт пользователя с lowercase email и хэшированным паролем."""
        user = User.objects.create_user(
            email='Test@Example.com', first_name='Иван',
            phone='+79990000100', password='pass12345',
        )
        assert user.pk is not None
        assert user.email == 'test@example.com'
        assert user.check_password('pass12345')
        assert user.is_active is True
        assert user.is_staff is False

    def test_create_user_without_email(self):
        """create_user без email → ValueError."""
        with pytest.raises(ValueError, match='Email'):
            User.objects.create_user(email='', first_name='Иван', phone='+79990000101')

    def test_create_user_without_first_name(self):
        """create_user без first_name → ValueError."""
        with pytest.raises(ValueError, match='Имя'):
            User.objects.create_user(email='x@test.com', first_name='', phone='+79990000102')

    def test_create_user_without_phone(self):
        """create_user без phone → ValueError."""
        with pytest.raises(ValueError, match='Телефон'):
            User.objects.create_user(email='x@test.com', first_name='Иван', phone='')

    def test_create_superuser(self):
        """create_superuser ставит is_staff/is_superuser/is_active."""
        user = User.objects.create_superuser(
            email='super@test.com', first_name='Супер',
            phone='+79990000103', password='pass12345',
        )
        assert user.is_staff is True
        assert user.is_superuser is True
        assert user.is_active is True

    def test_create_superuser_with_is_staff_false(self):
        """create_superuser с is_staff=False → ValueError."""
        with pytest.raises(ValueError, match='is_staff'):
            User.objects.create_superuser(
                email='super2@test.com', first_name='Супер',
                phone='+79990000104', password='pass12345',
                is_staff=False,
            )


class TestUserModel:
    """Тесты модели User (свойства, уникальность, save)."""

    def test_save_lowercases_email(self, client_user):
        """save() приводит email к lowercase."""
        client_user.email = 'NEW@EXAMPLE.COM'
        client_user.save()
        client_user.refresh_from_db()
        assert client_user.email == 'new@example.com'

    def test_name_display(self, client_user):
        """name_display возвращает first_name."""
        assert client_user.name_display == 'Клиент'

    def test_phone_display(self, client_user):
        """phone_display возвращает национальный формат."""
        assert client_user.phone_display == client_user.phone.as_national

    def test_str(self, client_user):
        """__str__ возвращает name_display."""
        assert str(client_user) == 'Клиент'

    def test_is_master_false(self, client_user):
        """is_master = False для клиента."""
        assert client_user.is_master is False

    def test_is_master_true(self, master):
        """is_master = True для мастера."""
        assert master.user.is_master is True

    def test_is_master_staff_false(self, master):
        """is_master = False для мастера со is_staff=True."""
        master.user.is_staff = True
        master.user.save()
        assert master.user.is_master is False

    def test_is_active_master(self, master):
        """is_active_master = True для активного мастера."""
        assert master.user.is_active_master is True

    def test_is_active_master_inactive(self, master):
        """is_active_master = False для неактивного мастера."""
        master.is_active = False
        master.save()
        assert master.user.is_active_master is False

    def test_is_client(self, client_user):
        """is_client = True для клиента."""
        assert client_user.is_client is True

    def test_is_client_for_staff_false(self, staff_user):
        """is_client = False для staff."""
        assert staff_user.is_client is False

    def test_email_unique_case_insensitive(self, client_user):
        """Email уникален case-insensitive (IntegrityError)."""
        with pytest.raises(IntegrityError):
            User.objects.create_user(
                email='CLIENT@TEST.COM', first_name='Другой',
                phone='+79990000105', password='x',
            )

    def test_phone_unique(self, client_user):
        """Phone уникален (IntegrityError)."""
        with pytest.raises(IntegrityError):
            User.objects.create_user(
                email='other@test.com', first_name='Другой',
                phone=client_user.phone, password='x',
            )


# ============================================================
# 2. utils.py — clean_user, токены
# ============================================================

class TestCleanUser:
    """Тесты UserValidationMixin.clean_user."""

    def test_master_cannot_be_staff(self, master):
        """Мастер не может быть staff."""
        master.user.is_staff = True
        with pytest.raises(ValidationError):
            master.user.clean_user()

    def test_client_with_appointments_cannot_be_staff(
        self, master, master_schedule, service, client_user, next_monday
    ):
        """Клиент с записями не может быть staff."""
        from apps.appointments.models import Appointment
        from apps.core.choices import StatusChoices
        naive = datetime.combine(next_monday, time(10, 0))
        dt = timezone.make_aware(naive, timezone.get_current_timezone())
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=dt, end_datetime=dt + service.duration,
            status=StatusChoices.BOOKED,
        )
        client_user.is_staff = True
        with pytest.raises(ValidationError):
            client_user.clean_user()

    def test_clean_user_can_be_staff(self, client_user):
        """Чистый пользователь может быть staff."""
        client_user.is_staff = True
        client_user.clean_user()

    def test_superuser_without_staff_blocked(self, client_user):
        """is_superuser без is_staff → ValidationError."""
        client_user.is_superuser = True
        client_user.is_staff = False
        with pytest.raises(ValidationError):
            client_user.clean_user()

    def test_master_without_perms_ok(self, master):
        """Мастер без прав — норма."""
        master.user.is_staff = False
        master.user.is_superuser = False
        master.user.clean_user()

    def test_client_with_appointments_without_perms_ok(
        self, master, master_schedule, service, client_user, next_monday
    ):
        """Клиент с записями без прав — норма."""
        from apps.appointments.models import Appointment
        from apps.core.choices import StatusChoices
        naive = datetime.combine(next_monday, time(10, 0))
        dt = timezone.make_aware(naive, timezone.get_current_timezone())
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=dt, end_datetime=dt + service.duration,
            status=StatusChoices.BOOKED,
        )
        client_user.is_staff = False
        client_user.is_superuser = False
        client_user.clean_user()

    def test_clean_user_superuser_and_staff_ok(self, client_user):
        """Чистый + is_staff + is_superuser — ок."""
        client_user.is_staff = True
        client_user.is_superuser = True
        client_user.clean_user()


class TestEmailChangeToken:
    """Тесты токенов смены email (make/parse)."""

    def test_make_and_parse(self, client_user):
        """Валидный токен → (user_id, new_email)."""
        token = make_email_change_token(client_user, 'new@example.com')
        user_id, new_email = parse_email_change_token(token)
        assert user_id == client_user.pk
        assert new_email == 'new@example.com'

    def test_parse_invalid(self):
        """Невалидный токен → (None, None)."""
        user_id, new_email = parse_email_change_token('garbage')
        assert user_id is None
        assert new_email is None

    def test_parse_expired(self, client_user):
        """Просроченный токен → (None, None)."""
        token = make_email_change_token(client_user, 'new@example.com')
        user_id, new_email = parse_email_change_token(token, max_age=0)
        assert user_id is None
        assert new_email is None


# ============================================================
# 3. forms.py
# ============================================================

class TestRegistrationForm:
    """Тесты RegistrationForm."""

    def _data(self, **overrides):
        """Базовые данные формы + overrides."""
        base = {
            'email': 'new@test.com',
            'first_name': 'Новый',
            'phone': '+79990000200',
            'password1': 'TestPass123!',
            'password2': 'TestPass123!',
        }
        base.update(overrides)
        return base

    def test_valid(self):
        """Валидные данные → форма валидна."""
        form = RegistrationForm(data=self._data())
        assert form.is_valid(), form.errors

    def test_duplicate_email(self, client_user):
        """Дубликат email → ошибка."""
        form = RegistrationForm(data=self._data(email='client@test.com'))
        assert not form.is_valid()
        assert 'email' in form.errors

    def test_duplicate_email_case_insensitive(self, client_user):
        """Дубликат email case-insensitive → ошибка."""
        form = RegistrationForm(data=self._data(email='CLIENT@TEST.COM'))
        assert not form.is_valid()
        assert 'email' in form.errors

    def test_duplicate_phone(self, client_user):
        """Дубликат телефона → ошибка."""
        form = RegistrationForm(data=self._data(phone=str(client_user.phone)))
        assert not form.is_valid()
        assert 'phone' in form.errors

    def test_passwords_mismatch(self):
        """Пароли не совпадают → ошибка."""
        form = RegistrationForm(data=self._data(password2='OtherPass123!'))
        assert not form.is_valid()
        assert 'password2' in form.errors

    def test_weak_password(self):
        """Слабый пароль → ошибка."""
        form = RegistrationForm(data=self._data(password1='123', password2='123'))
        assert not form.is_valid()

    def test_empty_first_name(self):
        """Пустой first_name → ошибка."""
        form = RegistrationForm(data=self._data(first_name=''))
        assert not form.is_valid()
        assert 'first_name' in form.errors

    def test_invalid_phone(self):
        """Невалидный телефон → ошибка."""
        form = RegistrationForm(data=self._data(phone='not-a-phone'))
        assert not form.is_valid()
        assert 'phone' in form.errors


class TestLoginForm:
    """Тесты LoginForm."""

    def test_valid(self, client_user):
        """Валидные данные → форма валидна."""
        form = LoginForm(data={
            'username': 'client@test.com',
            'password': 'testpass123',
        })
        assert form.is_valid(), form.errors

    def test_case_insensitive_email(self, client_user):
        """Email case-insensitive → форма валидна."""
        form = LoginForm(data={
            'username': 'CLIENT@TEST.COM',
            'password': 'testpass123',
        })
        assert form.is_valid(), form.errors

    def test_wrong_password(self, client_user):
        """Неверный пароль → ошибка."""
        form = LoginForm(data={
            'username': 'client@test.com',
            'password': 'wrong',
        })
        assert not form.is_valid()


class TestProfileEditForm:
    """Тесты ProfileEditForm."""

    def test_valid(self, client_user):
        """Валидные данные → форма валидна."""
        form = ProfileEditForm(
            data={
                'email': client_user.email,
                'first_name': 'НовоеИмя',
                'phone': str(client_user.phone),
            },
            instance=client_user,
        )
        assert form.is_valid(), form.errors

    def test_email_taken_by_other(self, client_user, staff_user):
        """Email занят другим → ошибка."""
        form = ProfileEditForm(
            data={
                'email': staff_user.email,
                'first_name': client_user.first_name,
                'phone': str(client_user.phone),
            },
            instance=client_user,
        )
        assert not form.is_valid()
        assert 'email' in form.errors

    def test_own_email_ok(self, client_user):
        """Свой email — ок."""
        form = ProfileEditForm(
            data={
                'email': client_user.email,
                'first_name': client_user.first_name,
                'phone': str(client_user.phone),
            },
            instance=client_user,
        )
        assert form.is_valid(), form.errors

    def test_phone_taken_by_other(self, client_user, staff_user):
        """Phone занят другим → ошибка."""
        form = ProfileEditForm(
            data={
                'email': client_user.email,
                'first_name': client_user.first_name,
                'phone': str(staff_user.phone),
            },
            instance=client_user,
        )
        assert not form.is_valid()
        assert 'phone' in form.errors

    def test_phone_invalid_format(self, client_user):
        """Невалидный формат телефона → ошибка."""
        form = ProfileEditForm(
            data={
                'email': client_user.email,
                'first_name': client_user.first_name,
                'phone': 'not-a-phone',
            },
            instance=client_user,
        )
        assert not form.is_valid()
        assert 'phone' in form.errors


class TestAdminUserChangeForm:
    """Тесты AdminUserChangeForm (права, M2M, мастер/клиент)."""

    def _data(self, user, **overrides):
        """Базовые данные формы + overrides."""
        base = {
            'email': user.email,
            'first_name': user.first_name,
            'phone': str(user.phone),
            'is_active': True,
            'is_staff': False,
        }
        base.update(overrides)
        return base

    def test_superuser_without_staff(self, client_user):
        """is_superuser без is_staff → ошибка."""
        form = AdminUserChangeForm(
            data=self._data(client_user, is_staff=False, is_superuser=True),
            instance=client_user,
        )
        assert not form.is_valid()
        assert 'is_superuser' in form.errors

    def test_master_with_staff(self, master):
        """Мастер + is_staff → ошибка."""
        form = AdminUserChangeForm(
            data=self._data(master.user, is_staff=True),
            instance=master.user,
        )
        assert not form.is_valid()

    def test_client_with_appointments_with_staff(
        self, master, master_schedule, service, client_user, next_monday
    ):
        """Клиент с записями + is_staff → ошибка."""
        from apps.appointments.models import Appointment
        from apps.core.choices import StatusChoices
        naive = datetime.combine(next_monday, time(10, 0))
        dt = timezone.make_aware(naive, timezone.get_current_timezone())
        Appointment.objects.create(
            client=client_user, master=master, service=service,
            start_datetime=dt, end_datetime=dt + service.duration,
            status=StatusChoices.BOOKED,
        )
        form = AdminUserChangeForm(
            data=self._data(client_user, is_staff=True),
            instance=client_user,
        )
        assert not form.is_valid()

    def test_clean_user_ok(self, client_user):
        """Чистый + is_staff → ок."""
        form = AdminUserChangeForm(
            data=self._data(client_user, is_staff=True),
            instance=client_user,
        )
        assert form.is_valid(), form.errors

    def test_groups_without_staff(self, client_user):
        """is_staff=False + groups → ошибка."""
        group = Group.objects.create(name='test_group')
        data = self._data(client_user, is_staff=False)
        data['groups'] = [group.pk]
        form = AdminUserChangeForm(data=data, instance=client_user)
        assert not form.is_valid()
        assert 'is_staff' in form.errors

    def test_user_permissions_without_staff(self, client_user):
        """is_staff=False + user_permissions → ошибка."""
        perm = Permission.objects.first()
        data = self._data(client_user, is_staff=False)
        data['user_permissions'] = [perm.pk]
        form = AdminUserChangeForm(data=data, instance=client_user)
        assert not form.is_valid()
        assert 'is_staff' in form.errors

    def test_groups_with_staff_clean_user_ok(self, client_user):
        """is_staff=True + groups + чистый → ок."""
        group = Group.objects.create(name='test_group_2')
        data = self._data(client_user, is_staff=True)
        data['groups'] = [group.pk]
        form = AdminUserChangeForm(data=data, instance=client_user)
        assert form.is_valid(), form.errors

    def test_remove_staff_from_superuser(self, superuser):
        """Снятие is_staff у superuser → ошибка (сначала снять is_superuser)."""
        form = AdminUserChangeForm(
            data=self._data(superuser, is_staff=False, is_superuser=True),
            instance=superuser,
        )
        assert not form.is_valid()
        assert 'is_superuser' in form.errors


# ============================================================
# 4. backend.py — EmailAuthBackend
# ============================================================

class TestEmailAuthBackend:
    """Тесты EmailAuthBackend (authenticate, get_user)."""

    def test_authenticate_valid(self, client_user):
        """Валидный email + пароль → User."""
        user = authenticate(username='client@test.com', password='testpass123')
        assert user == client_user

    def test_authenticate_case_insensitive(self, client_user):
        """Email case-insensitive → User."""
        user = authenticate(username='CLIENT@TEST.COM', password='testpass123')
        assert user == client_user

    def test_authenticate_wrong_password(self, client_user):
        """Неверный пароль → None."""
        user = authenticate(username='client@test.com', password='wrong')
        assert user is None

    def test_authenticate_nonexistent(self):
        """Несуществующий email → None."""
        user = authenticate(username='nobody@test.com', password='x')
        assert user is None

    def test_authenticate_inactive(self, client_user):
        """Неактивный пользователь → None."""
        client_user.is_active = False
        client_user.save()
        user = authenticate(username='client@test.com', password='testpass123')
        assert user is None

    def test_get_user_valid(self, client_user):
        """get_user по pk → User."""
        backend = EmailAuthBackend()
        user = backend.get_user(client_user.pk)
        assert user == client_user

    def test_get_user_nonexistent(self):
        """get_user несуществующего pk → None."""
        backend = EmailAuthBackend()
        assert backend.get_user(999999) is None

    def test_get_user_inactive(self, client_user):
        """get_user неактивного → None."""
        client_user.is_active = False
        client_user.save()
        backend = EmailAuthBackend()
        assert backend.get_user(client_user.pk) is None


# ============================================================
# 5. views.py
# ============================================================

class TestRegisterView:
    """Тесты register_view."""

    def test_get_anonymous(self, client):
        """GET аноним → 200, форма в контексте."""
        response = client.get(reverse('users:register'))
        assert response.status_code == 200
        assert 'form' in response.context

    def test_post_valid(self, client):
        """POST валид (с agree) → User создан, пароль хэширован."""
        response = client.post(reverse('users:register'), {
            'email': 'new@test.com',
            'first_name': 'Новый',
            'phone': '+79990000300',
            'password1': 'TestPass123!',
            'password2': 'TestPass123!',
            'agree': 'on',
        })
        assert response.status_code == 302
        assert User.objects.filter(email='new@test.com').exists()
        user = User.objects.get(email='new@test.com')
        assert user.check_password('TestPass123!')

    def test_post_valid_redirects_to_profile(self, client):
        """POST валид → редирект на users:profile."""
        response = client.post(reverse('users:register'), {
            'email': 'new@test.com',
            'first_name': 'Новый',
            'phone': '+79990000310',
            'password1': 'TestPass123!',
            'password2': 'TestPass123!',
            'agree': 'on',
        })
        assert response.status_code == 302
        assert response.url == reverse('users:profile')

    def test_post_valid_logs_in(self, client):
        """POST валид → пользователь залогинен."""
        response = client.post(reverse('users:register'), {
            'email': 'new2@test.com',
            'first_name': 'Новый2',
            'phone': '+79990000311',
            'password1': 'TestPass123!',
            'password2': 'TestPass123!',
            'agree': 'on',
        })
        assert response.status_code == 302
        assert '_auth_user_id' in client.session

    def test_post_without_agree(self, client):
        """POST без agree → User не создан."""
        response = client.post(reverse('users:register'), {
            'email': 'new@test.com',
            'first_name': 'Новый',
            'phone': '+79990000301',
            'password1': 'TestPass123!',
            'password2': 'TestPass123!',
        })
        assert response.status_code == 200
        assert not User.objects.filter(email='new@test.com').exists()

    def test_post_duplicate_email(self, client, client_user):
        """POST дубль email → User не создан."""
        response = client.post(reverse('users:register'), {
            'email': client_user.email,
            'first_name': 'Новый',
            'phone': '+79990000302',
            'password1': 'TestPass123!',
            'password2': 'TestPass123!',
            'agree': 'on',
        })
        assert response.status_code == 200
        assert User.objects.filter(email=client_user.email).count() == 1

    def test_post_duplicate_phone(self, client, client_user):
        """POST дубль phone → User не создан."""
        response = client.post(reverse('users:register'), {
            'email': 'new3@test.com',
            'first_name': 'Новый3',
            'phone': str(client_user.phone),
            'password1': 'TestPass123!',
            'password2': 'TestPass123!',
            'agree': 'on',
        })
        assert response.status_code == 200
        assert not User.objects.filter(email='new3@test.com').exists()

    def test_authenticated_redirect(self, client, client_user):
        """Авторизованный → редирект на profile."""
        client.force_login(client_user)
        response = client.get(reverse('users:register'))
        assert response.status_code == 302


class TestProfileEditView:
    """Тесты profile_edit_view."""

    def test_anonymous_redirect(self, client):
        """Аноним → редирект на login."""
        response = client.get(reverse('users:profile_edit'))
        assert response.status_code == 302
        assert 'login' in response.url

    def test_edit_without_email_change(self, client, client_user):
        """POST без смены email → профиль обновлён."""
        client.force_login(client_user)
        response = client.post(reverse('users:profile_edit'), {
            'email': client_user.email,
            'first_name': 'НовоеИмя',
            'phone': str(client_user.phone),
        })
        assert response.status_code == 302
        client_user.refresh_from_db()
        assert client_user.first_name == 'НовоеИмя'

    def test_edit_with_email_change_sends_mail(
        self, client, client_user, mailoutbox
    ):
        """POST смена email → письмо отправлено, email не изменился."""
        client.force_login(client_user)
        response = client.post(reverse('users:profile_edit'), {
            'email': 'new@test.com',
            'first_name': client_user.first_name,
            'phone': str(client_user.phone),
        })
        assert response.status_code == 302
        assert len(mailoutbox) == 1
        assert 'new@test.com' in mailoutbox[0].to
        client_user.refresh_from_db()
        assert client_user.email == 'client@test.com'

    def test_edit_email_taken_no_mail(self, client, client_user, staff_user, mailoutbox):
        """POST email занят → ошибка, письмо не отправлено."""
        client.force_login(client_user)
        response = client.post(reverse('users:profile_edit'), {
            'email': staff_user.email,
            'first_name': client_user.first_name,
            'phone': str(client_user.phone),
        })
        assert response.status_code == 200
        assert len(mailoutbox) == 0
        client_user.refresh_from_db()
        assert client_user.email == 'client@test.com'


class TestConfirmEmailChangeView:
    """Тесты confirm_email_change_view."""

    def test_valid_token_changes_email(self, client, client_user):
        """Валидный токен → email изменён."""
        client.force_login(client_user)
        token = make_email_change_token(client_user, 'new@test.com')
        response = client.get(reverse('users:confirm_email_change', args=[token]))
        assert response.status_code == 302
        client_user.refresh_from_db()
        assert client_user.email == 'new@test.com'

    def test_invalid_token(self, client, client_user):
        """Невалидный токен → email не изменён."""
        client.force_login(client_user)
        response = client.get(reverse('users:confirm_email_change', args=['garbage']))
        assert response.status_code == 302
        client_user.refresh_from_db()
        assert client_user.email == 'client@test.com'

    def test_other_user_token(self, client, client_user, staff_user):
        """Токен чужого пользователя → ошибка."""
        client.force_login(staff_user)
        token = make_email_change_token(client_user, 'new@test.com')
        response = client.get(reverse('users:confirm_email_change', args=[token]))
        assert response.status_code == 302
        client_user.refresh_from_db()
        assert client_user.email == 'client@test.com'

    def test_email_taken(self, client, client_user, staff_user):
        """Email уже занят → ошибка."""
        client.force_login(client_user)
        token = make_email_change_token(client_user, staff_user.email)
        response = client.get(reverse('users:confirm_email_change', args=[token]))
        assert response.status_code == 302
        client_user.refresh_from_db()
        assert client_user.email == 'client@test.com'

    def test_anonymous_redirect(self, client):
        """Аноним → редирект на login."""
        response = client.get(reverse('users:confirm_email_change', args=['anytoken']))
        assert response.status_code == 302
        assert 'login' in response.url


class TestCustomPasswordChangeView:
    """Тесты CustomPasswordChangeView."""

    def test_anonymous_redirect(self, client):
        """Аноним → редирект на login."""
        response = client.get(reverse('users:password_change'))
        assert response.status_code == 302
        assert 'login' in response.url

    def test_get(self, client, client_user):
        """GET авторизованный → 200."""
        client.force_login(client_user)
        response = client.get(reverse('users:password_change'))
        assert response.status_code == 200

    def test_post_valid(self, client, client_user):
        """POST валид → пароль изменён."""
        client.force_login(client_user)
        response = client.post(reverse('users:password_change'), {
            'old_password': 'testpass123',
            'new_password1': 'NewPass123!',
            'new_password2': 'NewPass123!',
        })
        assert response.status_code == 302
        client_user.refresh_from_db()
        assert client_user.check_password('NewPass123!')

    def test_post_wrong_old_password(self, client, client_user):
        """POST неверный старый пароль → ошибка."""
        client.force_login(client_user)
        response = client.post(reverse('users:password_change'), {
            'old_password': 'wrong',
            'new_password1': 'NewPass123!',
            'new_password2': 'NewPass123!',
        })
        assert response.status_code == 200
        client_user.refresh_from_db()
        assert client_user.check_password('testpass123')

    def test_return_url_in_success_url(self, client, client_user):
        """return_url сохраняется в get_success_url."""
        client.force_login(client_user)
        response = client.post(
            reverse('users:password_change') + '?return_url=/profile/',
            {
                'old_password': 'testpass123',
                'new_password1': 'NewPass123!',
                'new_password2': 'NewPass123!',
            },
        )
        assert response.status_code == 302
        assert 'return_url=' in response.url


class TestCustomPasswordResetView:
    """Тесты CustomPasswordResetView."""

    def test_get(self, client):
        """GET аноним → 200."""
        response = client.get(reverse('users:password_reset'))
        assert response.status_code == 200

    def test_post_valid_email_sends_mail(self, client, client_user, mailoutbox):
        """POST валидный email → письмо отправлено."""
        response = client.post(reverse('users:password_reset'), {'email': client_user.email})
        assert response.status_code == 302
        assert len(mailoutbox) == 1
        assert client_user.email in mailoutbox[0].to

    def test_post_nonexistent_email_no_mail(self, client, mailoutbox):
        """POST несуществующий email → письмо не отправлено."""
        response = client.post(reverse('users:password_reset'), {'email': 'nobody@test.com'})
        assert response.status_code == 302
        assert len(mailoutbox) == 0

    def test_return_url_in_context(self, client):
        """return_url передаётся в контекст."""
        response = client.get(reverse('users:password_reset') + '?return_url=/login/')
        assert response.status_code == 200
        assert response.context['return_url'] == '/login/'
