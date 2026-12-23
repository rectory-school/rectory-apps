from django import template
from django.contrib.auth.models import AnonymousUser
from django.template import Context

from accounts.models import User
from blackbaud.advising import get_advisees
from blackbaud.models import Teacher

register = template.Library()

GLOBAL_CACHE_KEY = "_cache"
IS_TEACHER_CACHE_KEY = "_is_teacher"
IS_ADVISOR_CACHE_KEY = "_is_advisor"


def _get_cache(context: Context) -> dict[str, bool]:
    if GLOBAL_CACHE_KEY not in context:
        context[GLOBAL_CACHE_KEY] = {}

    return context[GLOBAL_CACHE_KEY]


def _get_user(context: Context) -> User | None:
    request = context["request"]

    user: User | AnonymousUser = request.user

    if user.is_anonymous:
        return None

    return user


@register.simple_tag(takes_context=True)
def is_teacher(context: Context) -> bool:
    cache = _get_cache(context)

    if IS_TEACHER_CACHE_KEY in cache:
        return cache[IS_TEACHER_CACHE_KEY]

    def get() -> bool:
        user = _get_user(context)
        if not user:
            return False

        email = user.email
        if not email:
            return False

        return Teacher.objects.filter(email=email, active=True).exists()

    val = get()
    cache[IS_TEACHER_CACHE_KEY] = val
    return val


@register.simple_tag(takes_context=True)
def is_advisor(context: Context) -> bool:
    cache = _get_cache(context)

    if IS_ADVISOR_CACHE_KEY in cache:
        return cache[IS_ADVISOR_CACHE_KEY]

    def get() -> bool:
        user = _get_user(context)

        if not user:
            return False

        email = user.email
        if not email:
            return False

        teachers = Teacher.objects.filter(email__iexact=email, active=True)
        advisees = get_advisees(teachers)

        if advisees:
            return True

        return False

    val = get()
    cache[IS_ADVISOR_CACHE_KEY] = val
    return val
