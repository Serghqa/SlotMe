from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.http import HttpRequest
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.urls import reverse, resolve, Resolver404
from urllib.parse import urlparse


# Маппинг: имя URL → текст кнопки «Назад»
LABEL_MAP = {
    'appointments:client_appointments': 'Назад к записям',
    'users:profile': 'Отмена',
    'users:login': 'Отмена',
    'admin_panel:user_detail': 'Назад к пользователю',
    'admin_panel:master_list': 'Назад к мастерам',
    'admin_panel:appointment_list': 'Назад к записям',
    'admin_panel:master_schedule': 'Отмена',
    'masters:master_list': 'Назад к мастерам',
    'masters:master_detail': 'Отмена',
    'masters:masters_service': 'Назад к мастерам',
    'services:master_services': 'Назад к услугам мастера',
    'services:service_list': 'Назад к услугам',
}


def _is_safe_url(request: HttpRequest, url: str | None) -> bool:
    """
    Проверяет, что переданный URL не пустой и принадлежит текущему домену (защита от Open Redirect).
    """
    if not url:
        return False
    return url_has_allowed_host_and_scheme(
        url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    )


def _get_label_by_url(url: str, fallback: str = 'Назад') -> str:
    """Определяет текст кнопки по URL через resolve и LABEL_MAP."""
    try:
        parsed = urlparse(url)
        match = resolve(parsed.path)
        url_name = f"{match.namespace}:{match.url_name}" if match.namespace else match.url_name
        return LABEL_MAP.get(url_name, fallback) if url_name else fallback
    except Resolver404:
        return fallback


def get_next_url(request: HttpRequest, default_url: str) -> str:
    """
    Получает безопасный URL для редиректа после выполнения действия (например, POST-запроса).
    Ищет параметр 'next' в GET или POST данных.

    Args:
        request: Текущий объект HttpRequest.
        default_url: URL по умолчанию, если параметр 'next' отсутствует или небезопасен.

    Returns:
        Проверенный URL из запроса или default_url.
    """
    next_url = request.POST.get('next') or request.GET.get('next', '')
    if _is_safe_url(request, next_url):
        return next_url
    return default_url


def get_return_url(request: HttpRequest, default_url: str) -> str:
    """
    Получает безопасный URL для кнопки «Назад» или «Отмена».
    В первую очередь проверяет параметр 'return_url', при его отсутствии — 'next'.

    Args:
        request: Текущий объект HttpRequest.
        default_url: URL по умолчанию, если параметры возврата отсутствуют или небезопасны.

    Returns:
        Проверенный URL для возврата или default_url.
    """
    return_url = request.GET.get('return_url') or request.GET.get('next', '')
    if _is_safe_url(request, return_url):
        return return_url
    return default_url


def get_return_url_and_label(
    request: HttpRequest, default_url: str, default_label: str | None = None
) -> tuple[str, str]:
    """
    Возвращает кортеж (return_url, label) для отрисовки кнопки «Назад» в шаблоне.
    Текст кнопки автоматически определяется по имени маршрута из LABEL_MAP.

    Args:
        request: Текущий объект HttpRequest.
        default_url: Резервный URL, если пользователь зашел на страницу напрямую (без цепочки).
        default_label: Резервный текст кнопки для default_url.

    Returns:
        Кортеж (ссылка_назад, текст_кнопки).
    """
    return_url = get_return_url(request, default_url)

    # Если сработал default_url и передан явный default_label — берем его
    if return_url == default_url and default_label is not None:
        return default_url, default_label

    # Иначе (и для return_url из запроса, и для default_url без явного label) ищем в LABEL_MAP
    return return_url, _get_label_by_url(return_url)


def get_url_with_params(viewname: str, url_kwargs: dict | None = None, **kwargs) -> str:
    """
    Генерирует URL по имени маршрута и добавляет к нему очищенные от None/пустых значений GET-параметры.

    Args:
        viewname: Имя маршрута Django (например, 'masters:master_detail').
        url_kwargs: Словарь позиционных/именованных аргументов для reverse().
        **kwargs: GET-параметры для добавления в строку запроса.

    Returns:
        Готовый относительный URL со строкой запроса.
    """
    base_url = reverse(viewname, kwargs=url_kwargs)
    clean_kwargs = {k: v for k, v in kwargs.items() if v is not None and v != ''}
    if clean_kwargs:
        separator = '&' if '?' in base_url else '?'
        base_url = f"{base_url}{separator}{urlencode(clean_kwargs)}"
    return base_url


def get_paginated_page(queryset, page_number: int | str | None, per_page: int = 10):
    """
    Универсальная пагинация QuerySet с безопасной обработкой невалидных номеров страниц.
    """
    paginator = Paginator(queryset, per_page)
    try:
        page_obj = paginator.page(page_number or 1)
    except PageNotAnInteger:
        page_obj = paginator.page(1)
    except EmptyPage:
        page_obj = paginator.page(paginator.num_pages)
    return page_obj


def add_error(errors: dict, field_error: str, text_error: str) -> None:
    """
    Добавляет сообщение об ошибке к указанному полю, накапливая их в списке.
    """
    errors.setdefault(field_error, []).append(text_error)
