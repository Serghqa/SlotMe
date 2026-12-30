from django import forms
from phonenumber_field.formfields import PhoneNumberField

from apps.users.utils import BootstrapFormMixin


class GuestBookingForm(BootstrapFormMixin, forms.Form):
    """Форма для записи неавторизированного пользователя на услугу к мастеру."""
    guest_name = forms.CharField(
        max_length=100,
        label='Имя',
        widget=forms.TextInput(attrs={
            'placeholder': 'Введите имя',
        }),
    )
    guest_phone = PhoneNumberField(
        label='Телефон',
        widget=forms.TextInput(attrs={
            'placeholder': '+7 (999) 999-99-99',
        }),
    )
