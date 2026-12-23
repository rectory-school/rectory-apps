"""Tests for running the sync from the command line"""

import json
import socket
import threading
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests
from django.core.management import call_command
from django.utils import timezone

from blackbaud.models import (
    Class,
    Course,
    School,
    Student,
    StudentEnrollment,
    SyncConfig,
    Teacher,
    TeacherEnrollment,
)
from blackbaud.sync import SyncLostRecords, _inner_sync, _transform_schools


def _use_blackbaud(settings, port: int):
    url = f"http://127.0.0.1:{port}"
    settings.BLACKBAUD_TOKEN_URL = url
    settings.BLACKBAUD_API_BASE = url
    settings.BLACKBAUD_OAUTH_KEY = "key"
    settings.BLACKBAUD_OAUTH_SECRET = "secret"


@pytest.fixture()
def stalled_blackbaud(settings):
    """A Blackbaud server that accepts connections and never answers"""

    with socket.create_server(("127.0.0.1", 0)) as server:
        _use_blackbaud(settings, server.getsockname()[1])
        settings.BLACKBAUD_TIMEOUT = 0.1
        yield


class EmptySchool(BaseHTTPRequestHandler):
    """Answers like Blackbaud would for a school with no records"""

    def do_POST(self):
        # Closing with the body unread can reset the connection
        self.rfile.read(int(self.headers["Content-Length"]))
        self._respond({"access_token": "token", "expires_in": 3600})

    def do_GET(self):
        self._respond({"records": []})

    def _respond(self, data: dict):
        self.send_response(200)
        self.send_header("x-total-count", "0")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def log_message(self, *args):
        pass


@pytest.fixture()
def empty_blackbaud(settings):
    with ThreadingHTTPServer(("127.0.0.1", 0), EmptySchool) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        _use_blackbaud(settings, server.server_port)

        try:
            yield
        finally:
            server.shutdown()
            thread.join()


def _set_enabled(enabled: bool):
    config = SyncConfig.get_solo()
    config.sync_enabled = enabled
    config.save()


@pytest.mark.django_db
def test_successful_sync_records_the_time(empty_blackbaud):
    call_command("sis_sync")

    assert SyncConfig.get_solo().last_sync_time is not None


@pytest.mark.django_db
def test_disabled_sync_does_nothing(stalled_blackbaud, capsys):
    _set_enabled(False)

    call_command("sis_sync")

    assert SyncConfig.get_solo().last_sync_time is None
    assert "not currently enabled" in capsys.readouterr().out


@pytest.mark.django_db
@pytest.mark.parametrize("enabled,args", [(True, []), (False, ["--force"])])
def test_stalled_request_times_out(stalled_blackbaud, enabled: bool, args: list[str]):
    _set_enabled(enabled)

    with pytest.raises(requests.Timeout):
        call_command("sis_sync", *args)

    assert SyncConfig.get_solo().last_sync_time is None


@pytest.mark.django_db
def test_empty_response_changes_nothing(empty_blackbaud):
    School.objects.create(sis_id="school", name="School", active=True)

    with pytest.raises(SyncLostRecords, match="1 of the 1 schools in use"):
        call_command("sis_sync")

    assert School.objects.get().active
    assert SyncConfig.get_solo().last_sync_time is None


@pytest.mark.django_db
def test_mass_deactivation_can_be_allowed(empty_blackbaud, settings):
    settings.BLACKBAUD_ALLOW_MASS_DEACTIVATION = True
    School.objects.create(sis_id="school", name="School", active=True)

    call_command("sis_sync")

    assert not School.objects.get().active


@pytest.mark.django_db
@pytest.mark.parametrize("sent_as_inactive", [False, True])
@pytest.mark.parametrize(
    "total,kept,stopped",
    [
        (40, 19, True),
        (40, 20, False),
        # Too few to tell
        (11, 1, False),
    ],
)
def test_losing_most_records_stops_the_sync(
    total: int, kept: int, stopped: bool, sent_as_inactive: bool
):
    School.objects.bulk_create(
        School(sis_id=str(i), name="School", active=True) for i in range(total)
    )
    School.objects.create(sis_id="closed", name="School", active=False)
    rows = {
        str(i): {
            "sourcedId": str(i),
            "name": "School",
            "status": "active" if i < kept else "tobedeleted",
        }
        for i in range(total if sent_as_inactive else kept)
    }

    if stopped:
        with pytest.raises(SyncLostRecords):
            _inner_sync(School, rows, _transform_schools)
    else:
        _inner_sync(School, rows, _transform_schools)

    active = School.objects.filter(active=True).count()
    assert active == (total if stopped else kept)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "model", [Course, Class, Student, StudentEnrollment, TeacherEnrollment]
)
@pytest.mark.parametrize("next_year_has_started", [False, True])
@pytest.mark.parametrize("ended_days_ago,stopped", [(1, False), (0, True)])
def test_a_finished_school_year_can_be_replaced(
    model, next_year_has_started: bool, ended_days_ago: int, stopped: bool
):
    """Blackbaud can drop all of these when it moves to the next year"""

    end = timezone.localdate() - timedelta(days=ended_days_ago)
    common = {"active": True, "begin_date": end - timedelta(days=280), "end_date": end}
    school = School.objects.create(sis_id="school", name="School", active=True)
    teacher = Teacher.objects.create(sis_id="teacher", active=True)
    for i in range(20):
        student = Student.objects.create(sis_id=str(i), active=True)
        course = Course.objects.create(sis_id=str(i), title="Math", active=True)
        section = Class.objects.create(
            sis_id=str(i), title="Math", course=course, school=school, active=True
        )
        enrollment = {"sis_id": str(i), "section": section, "school": school, **common}
        StudentEnrollment.objects.create(student=student, **enrollment)
        TeacherEnrollment.objects.create(teacher=teacher, **enrollment)

    rows = {}
    if next_year_has_started:
        rows = {"new": {"sourcedId": "new", "status": "active"}}

    def transform(row: dict) -> dict:
        # Enough to save a new record of any of these types
        values = {
            "title": "Math",
            "course": course,
            "school": school,
            "section": section,
            "student": student,
            "teacher": teacher,
            "begin_date": end,
            "end_date": end,
        }
        names = {field.name for field in model._meta.fields}
        return {name: value for name, value in values.items() if name in names}

    if stopped:
        with pytest.raises(SyncLostRecords, match="20 of the 20"):
            _inner_sync(model, rows, transform)
    else:
        _inner_sync(model, rows, transform)

    assert model.objects.filter(active=True).count() == (20 if stopped else len(rows))
