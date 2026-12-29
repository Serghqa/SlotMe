from django.db.models import Exists, OuterRef, QuerySet

from .models import Category, Service


def get_available_services(master=None, with_category=True) -> QuerySet[Service]:
    """
    Возвращает активные услуги из активных категорий.
    """
    if master is not None:
        queryset = master.services.filter(
            is_active=True,
            category__is_active=True
        )
    else:
        queryset = Service.objects.filter(
            is_active=True,
            category__is_active=True,
            masters__is_active=True,
            masters__user__is_active=True,
        ).distinct()

    return queryset.select_related('category') if with_category else queryset


def filter_by_category_slug(services_queryset, category_slug) -> tuple[QuerySet[Service], QuerySet[Category], Category | None]:
    """
    Отбирает непустые категории для переданного queryset услуг
    и фильтрует услуги по слагу категории.
    """
    has_services = services_queryset.filter(category=OuterRef('pk'))

    categories_queryset = Category.objects.filter(is_active=True).filter(Exists(has_services))

    selected_category = None
    if category_slug:
        selected_category = Category.objects.filter(slug=category_slug, is_active=True).first()
        if selected_category:
            services_queryset = services_queryset.filter(category=selected_category)

    return services_queryset, categories_queryset, selected_category
