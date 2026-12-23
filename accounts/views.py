"""Accounts views"""

from typing import Any

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import REDIRECT_FIELD_NAME, get_user_model, login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.views import LoginView
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.http.response import HttpResponseBase, HttpResponseRedirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView
from google.auth.transport import requests
from google.oauth2 import id_token
from loguru import logger

UserModel = get_user_model()

LOGIN_REDIRECT_URL = settings.LOGIN_REDIRECT_URL
USER_DID_LOGOUT_KEY = "user_did_logout"

allowed_domains = [domain.lower() for domain in settings.GOOGLE_HOSTED_DOMAINS]


class SocialLoginView(TemplateView):
    """Handle social login"""

    template_name = "accounts/login_social.html"

    def dispatch(
        self, request: HttpRequest, *args: Any, **kwargs: Any
    ) -> HttpResponseBase:
        if not settings.GOOGLE_OAUTH_CLIENT_ID:
            next_parameter = request.GET.get(REDIRECT_FIELD_NAME)
            url = reverse("accounts:login-native")

            if next_parameter:
                url = f"{url}?{REDIRECT_FIELD_NAME}={next_parameter}"

            return HttpResponseRedirect(url)

        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = super().get_context_data()
        next_parameter = self.request.GET.get(REDIRECT_FIELD_NAME)
        if next_parameter:
            context["next"] = next_parameter

        context["google_oauth_client_id"] = settings.GOOGLE_OAUTH_CLIENT_ID
        context["google_login_url"] = self.request.build_absolute_uri(
            reverse("accounts:login")
        )
        context["google_redirect_to"] = next_parameter or "/"
        context["redirect_field_name"] = REDIRECT_FIELD_NAME
        # Signing someone straight back in would undo logging out
        context["disable_auto_login"] = (
            self.request.user.is_authenticated
            or self.request.session.get(USER_DID_LOGOUT_KEY, False)
        )

        return context

    def post(self, request: HttpRequest) -> HttpResponse:
        """Handle the sign in token"""

        redirect_to = _get_next_url(request, "/")
        credential = request.POST["credential"]
        id_info = id_token.verify_oauth2_token(
            credential, requests.Request(), settings.GOOGLE_OAUTH_CLIENT_ID
        )

        first_name = id_info["given_name"]
        last_name = id_info["family_name"]
        email = id_info["email"]

        if not _hosted_domain_allowed(id_info):
            # Without this, the login page would sign them straight back in
            request.session[USER_DID_LOGOUT_KEY] = True

            if len(allowed_domains) == 1:
                msg = str(_("Login is only allowed from "))
                msg += allowed_domains[0]
            else:
                msg = str(
                    _("Login is only allowed from one of the following domains: ")
                )
                msg += ", ".join(allowed_domains)
                msg += " " + str(_("domains"))

            messages.add_message(request, messages.ERROR, msg)

            return HttpResponseRedirect(request.get_full_path())

        try:
            #  pylint: disable=invalid-name
            user = UserModel.objects.get(email=email)

            if not user.is_active:
                return JsonResponse(
                    {
                        "success": False,
                        "error": _(
                            "Your account is not currently active",
                        ),
                    }
                )

        except UserModel.DoesNotExist:
            user = UserModel(email=email)

        attr_map = {
            "first_name": first_name,
            "last_name": last_name,
        }

        do_save = False
        if not user.pk:
            do_save = True

        for attr_name, desired_value in attr_map.items():
            current_value = getattr(user, attr_name)
            if current_value != desired_value:
                setattr(user, attr_name, desired_value)
                do_save = True

        if do_save:
            user.save()

        login(request, user)
        request.session[USER_DID_LOGOUT_KEY] = False
        return HttpResponseRedirect(redirect_to)


class NativeLoginView(LoginView):
    """Our login view"""

    template_name = "accounts/login_native.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = super().get_context_data(**kwargs)

        context["disable_auto_login"] = True
        return context


def logout(request: HttpRequest) -> HttpResponseRedirect:
    """Log out the user and flag their session to not log back in quickly"""

    next_url = _get_next_url(request, "/")

    # Anonymous visitors are left alone, so this public URL doesn't use the database
    if request.user.is_authenticated:
        auth_logout(request)
        request.session[USER_DID_LOGOUT_KEY] = True

    return HttpResponseRedirect(next_url)


def reset_session(request: HttpRequest) -> HttpResponseRedirect:
    """Clear the user's session"""

    next_url = _get_next_url(request, "/")
    request.session.flush()
    return HttpResponseRedirect(next_url)


def _get_next_url(request: HttpRequest, default: str) -> str:
    """The requested redirect URL if it's on this site, otherwise the default"""

    next_url = request.GET.get(REDIRECT_FIELD_NAME)

    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url

    return default


def _hosted_domain_allowed(id_info: dict) -> bool:
    email = id_info["email"]

    hosted_domain = id_info.get("hd", "").lower()

    if not allowed_domains:
        return True

    if hosted_domain in allowed_domains:
        return True

    if UserModel.objects.filter(email=email, allow_google_hd_bypass=True).exists():
        logger.bind(
            email=email,
            hosted_domain=hosted_domain,
            allowed_domains=allowed_domains,
        ).info("Bypassing hosted domain rejection due to existing email")
        return True

    logger.bind(
        email=email,
        hosted_domain=hosted_domain,
        allowed_domains=allowed_domains,
    ).info("Rejecting Google login hosted domain checked login")
    return False
