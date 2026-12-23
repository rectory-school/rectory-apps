"""SIS views, which are served from the admin"""

from collections import defaultdict
from typing import Any

from django.contrib import admin
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.views.generic import TemplateView

from blackbaud.advising import get_advisees
from blackbaud.models import Student, Teacher


class AdviseeReport(PermissionRequiredMixin, TemplateView):
    template_name = "admin/blackbaud/advisee_report.html"

    permission_required = "blackbaud.view_advisor_list_report"

    def get_context_data(self, **kwargs: dict[str, Any]) -> dict[str, Any]:
        context = super().get_context_data(**kwargs)
        context.update(admin.site.each_context(self.request))
        context["title"] = "Advisee report"
        advisees = get_advisees()
        advisee_list = sorted(
            advisees,
            key=lambda pair: (pair.student.family_name, pair.student.given_name),
        )

        advisees_by_advisor: defaultdict[Teacher, list[Student]] = defaultdict(list)
        for pair in advisees:
            advisees_by_advisor[pair.teacher].append(pair.student)

        advisees_by_advisor_list = sorted(
            advisees_by_advisor.items(),
            key=lambda pair: (
                pair[0].family_name,
                pair[0].given_name,
            ),  # Sort on teacher last name, first name
        )

        context["advisee_list"] = advisee_list
        context["advisees_by_advisor"] = advisees_by_advisor_list

        return context
