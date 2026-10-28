from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect
from .forms import RegistrationForm, ProfileEditForm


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
        form = ProfileEditForm(request.POST, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, 'Профиль обновлён.')
            return redirect('users:profile')
    else:
        form = ProfileEditForm(instance=request.user)
    return render(request, 'users/profile_edit.html', {'form': form})
