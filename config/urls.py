"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
import os
from django.contrib import admin
from django.conf import settings
from django.urls import path, include
from apps.core.views import home_view


urlpatterns = [
    path(os.getenv('DJANGO_ADMIN_URL', 'admin/'), admin.site.urls),
    path('', home_view, name='home'),
    path('', include('apps.users.urls')),
    path('services/', include('apps.services.urls')),
    path('masters/', include('apps.masters.urls')),
    path('appointments/', include('apps.appointments.urls')),
    path('admin_panel/', include('apps.admin_panel.urls')),
]

if settings.DEBUG:
    from debug_toolbar.toolbar import debug_toolbar_urls
    from django.conf.urls.static import static

    urlpatterns += debug_toolbar_urls()
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
