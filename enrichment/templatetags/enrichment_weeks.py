"""Links that stay on the week being viewed"""

from typing import Any

from django import template
from django.template.context import Context

from enrichment import weeks

register = template.Library()


@register.simple_tag(takes_context=True)
def week_url(context: Context, view_name: str, **kwargs: Any) -> str:
    return weeks.week_url(view_name, context.get("selected_week"), **kwargs)


@register.simple_tag(takes_context=True)
def home_url(context: Context) -> str:
    return weeks.home_url(context.get("selected_week"))
