"""core URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/3.2/topics/http/urls/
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

import hijack.urls
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

import accounts.urls
import accounts.views
import enrichment.urls
import enrichment.views

# The SIS tools pages became a single report in the admin
advisee_report = RedirectView.as_view(
    pattern_name="admin:blackbaud_advisee_report", permanent=True
)

urlpatterns = [
    path("", enrichment.views.Index.as_view(), name="home"),
    path("week/<week:week>/", enrichment.views.Index.as_view(), name="home"),
    path("accounts/", include(accounts.urls)),
    # I want admin to use my login page - intercept it's call
    path("admin/login/", accounts.views.SocialLoginView.as_view()),
    path("admin/", admin.site.urls),
    path("blackbaud/", advisee_report),
    path("blackbaud/reports/advisors/", advisee_report),
    path("enrichment/", include(enrichment.urls)),
    path("hijack/", include(hijack.urls)),
]

if settings.DEBUG:
    import debug_toolbar

    urlpatterns = urlpatterns + static(
        settings.MEDIA_URL, document_root=settings.MEDIA_ROOT
    )
    urlpatterns.append(path("__debug__/", include(debug_toolbar.urls)))
