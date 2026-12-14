from .base import *  # noqa

DEBUG = True

ALLOWED_HOSTS = ['localhost', '127.0.0.1', '*']
CSRF_TRUSTED_ORIGINS = [
    'http://192.168.9.98:8000',
    'http://127.0.0.1:8000',
    'http://localhost:8000',
    'http://192.168.9.1:8000',
]

# Django Debug Toolbar
INSTALLED_APPS += ['debug_toolbar', 'django_extensions',]
# Ставим toolbar после SecurityMiddleware (требование django-debug-toolbar)
MIDDLEWARE.insert(1, 'debug_toolbar.middleware.DebugToolbarMiddleware')

INTERNAL_IPS = ['127.0.0.1']

# Почта (для разработки — console)
EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
DEFAULT_FROM_EMAIL = 'noreply@slotme.ru'
