from django import forms
from django.core.exceptions import ValidationError

from apps.users.utils import BootstrapFormMixin
from .models import ScheduleException


class ScheduleExceptionForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ScheduleException
        fields = ('date', 'is_working', 'start_time', 'end_time', 'reason')
        widgets = {
            'date': forms.DateInput(attrs={'class': 'form-control', 'readonly': True}, format='%Y-%m-%d'),
            'start_time': forms.TimeInput(attrs={'readonly': True, 'placeholder': 'HH:MM'}, format='%H:%M'),
            'end_time': forms.TimeInput(attrs={'readonly': True, 'placeholder': 'HH:MM'}, format='%H:%M'),
        }

    def __init__(self, *args, master=None, **kwargs):
        self.master = master
        super().__init__(*args, **kwargs)
        if self.master and not self.instance.master_id:
            self.instance.master = self.master

    def clean(self):
        cleaned_data = super().clean()
        date = cleaned_data.get('date')

        if date and self.instance.master_id:
            exists = ScheduleException.objects.filter(
                master_id=self.instance.master_id,
                date=date,
            ).exclude(pk=self.instance.pk).exists()

            if exists:
                raise ValidationError({
                    'date': 'У мастера уже есть исключение на эту дату.'
                })

        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        if commit:
            instance.save()
        return instance
