from django.contrib import admin
from django.contrib.admin import RelatedOnlyFieldListFilter
from django.db.models import Count, Q
from django.db.models.query import QuerySet
from django.http import HttpRequest
from .models import Service, Category


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ('name', 'category', 'price_display', 'duration_display', 'is_active')
    list_filter = ('is_active', ('category', RelatedOnlyFieldListFilter), ('masters', RelatedOnlyFieldListFilter))
    list_select_related = ('category',)
    list_per_page = 15
    search_fields = ('name', 'description')
    list_editable = ('is_active',)

    @admin.display(description='Длительность')
    def duration_display(self, obj):
        return obj.duration_display

    @admin.display(description='Стоимость')
    def price_display(self, obj):
        return obj.price_display


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'is_active', 'active_services', 'total_services')
    list_filter = ('is_active',)
    list_per_page = 15
    search_fields = ('name', 'slug')
    prepopulated_fields = {'slug': ('name',)}
    list_editable = ('is_active',)

    @admin.display(description='Активные услуги')
    def active_services(self, obj):
        return obj._active_services

    @admin.display(description='Всего услуг')
    def total_services(self, obj):
        return obj._total_services

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        return queryset.annotate(
            _total_services=Count('services'),
            _active_services=Count('services', filter=Q(services__is_active=True))
        )
