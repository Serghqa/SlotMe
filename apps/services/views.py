from django.apps import apps
from django.shortcuts import render, get_object_or_404
from django.urls import reverse

from apps.core.utils import get_paginated_page, get_return_url_and_label
from .utils import get_available_services, filter_by_category_slug


Master = apps.get_model('masters', 'Master')


def service_list_view(request):
    """
    Страница со списком услуг.
    """
    category_slug = request.GET.get('category')

    services_queryset = get_available_services()
    services_queryset, categories_queryset, selected_category = \
        filter_by_category_slug(services_queryset, category_slug)

    page = request.GET.get('page', 1)
    services_page = get_paginated_page(services_queryset, page, 5)

    context = {
        'services': services_page,
        'categories': categories_queryset,
        'selected_category': selected_category
    }

    return render(request, 'services/service_list.html', context)


def services_by_master_view(request, master_id):
    """
    Отображает список активных услуг конкретного мастера
    """
    master = get_object_or_404(
        Master,
        id=master_id,
        is_active=True,
        user__is_active=True
    )
    category_slug = request.GET.get('category')

    services_queryset = get_available_services(master)
    services_queryset, categories_queryset, selected_category = \
        filter_by_category_slug(services_queryset, category_slug)

    page = request.GET.get('page', 1)
    services_page = get_paginated_page(services_queryset, page, 5)

    return_url, return_url_label = get_return_url_and_label(
        request=request,
        default_url=reverse('masters:master_list'),
    )

    context = {
        'master': master,
        'services': services_page,
        'categories': categories_queryset,
        'selected_category': selected_category,
        'return_url': return_url,
        'return_url_label': return_url_label
    }
    return render(request, 'services/master_services.html', context)
