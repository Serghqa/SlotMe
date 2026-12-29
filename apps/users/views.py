from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.mail import send_mail
from django.shortcuts import render, redirect
from django.urls import reverse, reverse_lazy
from django.utils.http import urlencode

from apps.core.utils import get_return_url_and_label, get_next_url
from .forms import RegistrationForm, ProfileEditForm, UserPasswordChangeForm, UserPasswordResetForm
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
    return_url, return_url_label = get_return_url_and_label(
        request,
        default_url=reverse('users:profile'),
    )
    next_url = get_next_url(request, return_url)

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

            return redirect(next_url)
    else:
        form = ProfileEditForm(instance=request.user)

    context = {
        'form': form,
        'return_url': return_url,
        'return_url_label': return_url_label
    }
    return render(request, 'users/profile_edit.html', context)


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


class CustomPasswordChangeView(auth_views.PasswordChangeView):
    template_name = 'registration/password_change_form.html'
    form_class = UserPasswordChangeForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        return_url, return_url_label = get_return_url_and_label(
            self.request,
            default_url=reverse('users:profile'),
        )
        context['return_url'] = return_url
        context['return_url_label'] = return_url_label

        return context

    def get_success_url(self):
        base_url = reverse('users:password_change_done')
        return_url = self.request.GET.get('return_url')
        if return_url:
            return f"{base_url}?{urlencode({'return_url': return_url})}"

        return base_url


class CustomPasswordResetView(auth_views.PasswordResetView):
    template_name = 'registration/password_reset_form.html'
    email_template_name = 'registration/password_reset_email.html'
    subject_template_name = 'registration/password_reset_subject.txt'
    form_class = UserPasswordResetForm
    from_email = settings.EMAIL_HOST_USER
    success_url = reverse_lazy('users:password_reset_done')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        return_url, return_url_label = get_return_url_and_label(
            self.request,
            default_url=reverse('users:login'),
        )
        context['return_url'] = return_url
        context['return_url_label'] = return_url_label

        return context
