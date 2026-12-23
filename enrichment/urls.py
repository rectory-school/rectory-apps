"""URLs for enrichment system"""

from django.urls import path
from django.views.generic import RedirectView

from . import views

app_name = "enrichment"
urlpatterns = [
    # The menu moved to the home page
    path("", RedirectView.as_view(pattern_name="home", permanent=True)),
    path(
        "reports/students/",
        views.StudentDestinationsView.as_view(),
        name="student-destinations",
    ),
    path(
        "reports/locations/",
        views.LocationRostersView.as_view(),
        name="location-rosters",
    ),
    path(
        "reports/locations/export/",
        views.LocationRostersExportView.as_view(),
        name="location-rosters-export",
    ),
    # The one weekly report was split in two
    path(
        "reports/weekly/",
        RedirectView.as_view(
            pattern_name="enrichment:student-destinations",
            permanent=True,
            query_string=True,
        ),
    ),
    path("assign/", views.AssignView.as_view(), name="assign"),
    path("assign/all/", views.AssignAllView.as_view(), name="assign-all"),
    path("assign/bulk/", views.BulkAssignView.as_view(), name="assign-bulk"),
    path("advisees/", views.AdviseeListView.as_view(), name="advisee-list"),
    path("advisors/", views.AdvisorListView.as_view(), name="advisor-list"),
    path(
        "assign/unassigned/",
        views.AssignUnassignedView.as_view(),
        name="assign-unassigned",
    ),
    path(
        "assign/student/<int:student_id>/",
        views.AssignByStudentView.as_view(),
        name="assign-student",
    ),
    path(
        "assign/for_advisor/<int:teacher_id>/",
        views.AssignForAdvisorView.as_view(),
        name="assign-for-teacher",
    ),
    path("assign/save/", views.assign, name="assign-save"),
]
