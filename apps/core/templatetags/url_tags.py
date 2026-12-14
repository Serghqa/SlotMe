from django import template
from django.urls import reverse
from django.utils.http import urlencode


register = template.Library()


@register.simple_tag(takes_context=True)
def param_replace(context, **kwargs):
    """
    Возвращает строку GET-параметров, обновляя или добавляя новые значения.
    Если значение равно None или пустой строке, параметр удаляется.
    """
    query_params = context['request'].GET.copy()

    for key, value in kwargs.items():
        if value is not None and value != '':
            query_params[key] = value
        else:
            query_params.pop(key, None)

    return query_params.urlencode()


@register.inclusion_tag('includes/pagination.html', takes_context=True)
def render_pagination(context, page_obj):
    """
    Рендерит универсальный блок пагинации.
    Передает текущий контекст запроса (для param_replace) и сам объект страницы.
    """

    request = context['request']
    return {
        'request': request,
        'page_obj': page_obj,
    }


@register.simple_tag(takes_context=True)
def nav_deeper(context: dict, viewname: str, *args, **kwargs) -> str:
    """
    Формирует ссылку для перехода ВГЛУБЬ иерархии (из списка в карточку
    или из карточки на страницу редактирования).
    Сохраняет текущий полный путь страницы (включая фильтры, пагинацию
    и предыдущий return_url) в параметр ?return_url=.
    """
    request = context.get('request')
    base_url = reverse(viewname, args=args, kwargs=kwargs)

    if not request:
        return base_url

    separator = '&' if '?' in base_url else '?'
    return f"{base_url}{separator}{urlencode({'return_url': request.get_full_path()})}"


@register.simple_tag(takes_context=True)
def nav_sibling(context: dict, viewname: str, *args, **kwargs) -> str:
    """
    Формирует ссылку для перехода ВШИРЬ (переключение вкладок внутри карточки
    или переход между соседними разделами одного уровня).
    Пробрасывает текущий ?return_url= дальше без изменений, чтобы кнопка «Назад»
    вела на исходную родительскую страницу.
    """
    request = context.get('request')
    base_url = reverse(viewname, args=args, kwargs=kwargs)

    if not request:
        return base_url

    return_url = request.GET.get('return_url')
    if return_url:
        separator = '&' if '?' in base_url else '?'
        return f"{base_url}{separator}{urlencode({'return_url': return_url})}"

    return base_url
