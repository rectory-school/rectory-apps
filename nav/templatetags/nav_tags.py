"""Core template tags"""

from django import template
from django.template import Context
from django.urls import NoReverseMatch, reverse
from django.utils.html import format_html

from accounts.admin_staff_monkeypatch import patched_has_permission

register = template.Library()

ClassList = list[str] | None


@register.simple_tag(takes_context=True)
def auth_button(context: Context) -> str:
    """Logout button for nav"""

    request = context["request"]
    current_path = request.path
    current_user = request.user

    if current_user.is_anonymous:
        return _nav_item("Log in", reverse("accounts:login") + "?next=" + current_path)

    if current_user.is_hijacked:
        release_url = reverse("hijack:release")
        title = f"Release {current_user}"
        href = release_url + "?next=" + current_path
        hover = f"ID: {current_user.pk}\nEmail: {current_user.email}"
        return _nav_item(title, href, link_classes=["link-form-post"], hover=hover)

    title = f"Log off {current_user}"
    href = reverse("accounts:logout") + "?next=" + current_path
    hover = f"ID: {current_user.pk}\nEmail: {current_user.email}"
    return _nav_item(title, href, link_classes=["g_id_signout"], hover=hover)


@register.simple_tag(takes_context=True)
def nav_item(
    context: Context,
    title: str,
    url_name: str,
    required_permission: str | None = None,
) -> str:
    """Determine if the active URL is the current URL"""

    request = context["request"]
    current_path = request.path

    if required_permission:
        if required_permission == "special:staff":
            if not patched_has_permission(request):
                return ""

        elif not request.user.has_perm(required_permission):
            return ""

    try:
        url = reverse(url_name)
    except NoReverseMatch:
        url = url_name
        return _nav_item(title, url)

    if url == current_path:
        return _nav_item(title, url, ["active"])

    return _nav_item(title, url)


def _nav_item(
    title: str,
    url: str,
    li_classes: ClassList = None,
    link_classes: ClassList = None,
    hover: str = "",
) -> str:
    """String for an available nav item"""

    li_class = _get_class(li_classes, "nav-item")
    a_class = _get_class(link_classes, "nav-link")
    title_attr = format_html(' title="{}"', hover) if hover else ""

    return format_html(
        '<li class="{}"{}><a class="{}" href="{}">{}</a></li>',
        li_class,
        title_attr,
        a_class,
        url,
        title,
    )


def _get_class(extra_classes: ClassList, *base_classes: str) -> str:
    return " ".join([*base_classes, *(extra_classes or [])])
