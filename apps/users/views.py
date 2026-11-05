from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core.mail import send_mail
from django.shortcuts import render, redirect
from django.urls import reverse
from .forms import RegistrationForm, ProfileEditForm
from .models import User
from .utils import make_email_change_token, parse_email_change_token


def register_view(request):
    """
    Представление регистрации пользователя.
    """
    if request.user.is_authenticated:
        return redirect('users:profile')

    if request.method == 'POST':
        form = RegistrationForm(request.POST)
        if form.is_valid():
            if not request.POST.get('agree'):
                form.add_error(None, 'Необходимо согласие с условиями.')
            else:
                user = form.save()
                login(request, user, backend='apps.users.backend.EmailAuthBackend')
                messages.success(request, f"Регистрация прошла успешно! Добро пожаловать, {user.name_display}!")
                return redirect('users:profile')
    else:
        form = RegistrationForm()

    return render(request, 'registration/register.html', {'form': form})


@login_required
def profile_view(request):
    """
    Представление профиля пользователя.
    """
    return render(request, 'users/profile.html')


@login_required
def profile_edit_view(request):
    """Редактирование профиля."""
    if request.method == 'POST':
        old_email = request.user.email
        form = ProfileEditForm(request.POST, instance=request.user)
        if form.is_valid():
            new_email = form.cleaned_data.get('email', '').lower()
            if new_email and new_email != old_email:
                token = make_email_change_token(request.user, new_email)
                confirm_url = request.build_absolute_uri(
                    reverse('users:confirm_email_change', kwargs={'token': token})
                )
                send_mail(
                    'Подтверждение смены email — SlotMe',
                    f'Для смены email перейдите по ссылке:\n{confirm_url}\n\n'
                    f'Ссылка действительна 1 час.',
                    settings.DEFAULT_FROM_EMAIL,
                    [new_email],
                    fail_silently=False
                )
                form.instance.email = old_email
                form.save()
                messages.info(
                    request,
                    'На новый email отправлено письмо для подтверждения. '
                    'Email изменится после перехода по ссылке.'
                )
            else:
                form.save()
                messages.success(request, 'Профиль обновлён.')

            return redirect('users:profile')
    else:
        form = ProfileEditForm(instance=request.user)

    return render(request, 'users/profile_edit.html', {'form': form})


def confirm_email_change_view(request, token):
    if not request.user.is_authenticated:
        return redirect('users:login')

    user_id, new_email = parse_email_change_token(token)
    if not user_id or not new_email:
        messages.error(request, 'Ссылка недействительна или истекла.')
        return redirect('users:profile')

    if request.user.pk != user_id:
        messages.error(request, 'Ссылка не для вашего аккаунта.')
        return redirect('users:profile')

    if User.objects.filter(email=new_email).exclude(pk=user_id).exists():
        messages.error(request, 'Этот email уже занят другим пользователем.')
        return redirect('users:profile')

    request.user.email = new_email
    request.user.save(update_fields=['email'])
    messages.success(request, 'Email успешно изменён.')
    return redirect('users:profile')
