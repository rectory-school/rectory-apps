"""URLs for enrichment system"""

from django.urls import URLPattern, path
from django.views import View
from django.views.generic import RedirectView

from . import views

app_name = "enrichment"


def weekly(route: str, view: type[View], name: str) -> list[URLPattern]:
    """A page for the current week, and its twin for the week in the URL"""

    as_view = view.as_view()

    return [
        path(route, as_view, name=name),
        path(f"{route}<week:week>/", as_view, name=name),
    ]


urlpatterns = [
    # The menu moved to the home page
    path("", RedirectView.as_view(pattern_name="home", permanent=True)),
    *weekly("reports/students/", views.StudentDestinationsView, "student-destinations"),
    *weekly("reports/locations/", views.LocationRostersView, "location-rosters"),
    *weekly(
        "reports/locations/export/",
        views.LocationRostersExportView,
        "location-rosters-export",
    ),
    # The one weekly report was split in two
    path(
        "reports/weekly/",
        RedirectView.as_view(
            pattern_name="enrichment:student-destinations", permanent=True
        ),
    ),
    *weekly("assign/", views.AssignView, "assign"),
    *weekly("assign/all/", views.AssignAllView, "assign-all"),
    path("assign/bulk/", views.BulkAssignView.as_view(), name="assign-bulk"),
    *weekly("advisees/", views.AdviseeListView, "advisee-list"),
    *weekly("advisors/", views.AdvisorListView, "advisor-list"),
    *weekly("assign/unassigned/", views.AssignUnassignedView, "assign-unassigned"),
    *weekly(
        "assign/student/<int:student_id>/",
        views.AssignByStudentView,
        "assign-student",
    ),
    *weekly(
        "assign/for_advisor/<int:teacher_id>/",
        views.AssignForAdvisorView,
        "assign-for-teacher",
    ),
    path("assign/save/", views.assign, name="assign-save"),
]
