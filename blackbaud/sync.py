"""Synchronization methods for Blackbaud"""

import time
import urllib.parse
from base64 import b64encode
from collections.abc import Callable, Iterable
from typing import Any

import django.contrib.auth.models
import requests
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date
from loguru import logger

from accounts.models import User
from blackbaud import models
from core.tracing import traced

UserModel = get_user_model()

# Losing more than this share of the records in use of one type stops the sync
MAX_DEACTIVATED_SHARE = 0.5
# Unless it is this few, as the share means little for a handful of records
MIN_DEACTIVATED = 10

# A record from the API, or the attributes to set from one
type Row = dict[str, Any]
type Transform = Callable[[Row], Row]


class SyncNotEnabled(Exception):
    """The sync has not been enabled"""


class SyncAlreadyRunning(Exception):
    """Another process is running the sync"""


class SyncLostRecords(Exception):
    """Blackbaud left out so many records that something is probably wrong"""


class SyncNotConfigured(Exception):
    def __init__(self, param_name: str):
        self.param_name = param_name


class API:
    """Blackbaud API management endpoint"""

    def __init__(self) -> None:
        self._access_token_expiration: float = 0
        self._cached_access_token: str = ""

    @property
    def _access_token(self) -> str:
        """Get the cached access token or create a new one"""

        if self._access_token_expiration < time.monotonic():
            resp = self._get_access_token_request()
            resp.raise_for_status()

            data = resp.json()
            self._cached_access_token = data["access_token"]
            expiration_delay = data["expires_in"] * 0.75
            # For sanity, only hold the bearer token available for 75% of its actual time to avoid the edge case
            self._access_token_expiration = time.monotonic() + expiration_delay

        return self._cached_access_token

    @property
    def _token_url(self) -> str:
        if out := settings.BLACKBAUD_TOKEN_URL:
            return out

        raise SyncNotConfigured("BLACKBAUD_TOKEN_URL")

    @property
    def _api_base_url(self) -> str:
        if out := settings.BLACKBAUD_API_BASE:
            return out

        raise SyncNotConfigured("BLACKBAUD_API_BASE")

    @property
    def _oauth_key(self) -> str:
        if out := settings.BLACKBAUD_OAUTH_KEY:
            return out

        raise SyncNotConfigured("BLACKBAUD_OAUTH_KEY")

    @property
    def _oauth_secret(self) -> str:
        if out := settings.BLACKBAUD_OAUTH_SECRET:
            return out

        raise SyncNotConfigured("BLACKBAUD_OAUTH_SECRET")

    def _get_access_token_request(self) -> requests.Response:
        data = {
            "grant_type": "client_credentials",
            "scope": "https://purl.imsglobal.org/spec/or/v1p1/scope/roster-core.readonly",
        }

        to_encode = f"{self._oauth_key}:{self._oauth_secret}"
        encoded_key = b64encode(to_encode.encode("ascii")).decode("ascii")

        headers = {"Authorization": f"Basic {encoded_key}"}

        resp = requests.post(
            self._token_url,
            data=data,
            headers=headers,
            timeout=settings.BLACKBAUD_TIMEOUT,
        )
        return resp

    @traced
    def get(self, endpoint: str) -> dict[str, Row]:
        headers = {
            "Authorization": f"Bearer {self._access_token}",
        }

        params = {"limit": 100, "offset": 0}

        records: list[Row] = []
        expected_count: int | None = None

        while expected_count is None or len(records) < expected_count:
            url = f"{self._api_base_url}{endpoint}?{urllib.parse.urlencode(params)}"
            logger.bind(url=url).debug("Getting URL")
            resp = requests.get(
                url, headers=headers, timeout=settings.BLACKBAUD_TIMEOUT
            )
            resp.raise_for_status()
            json_data = resp.json()
            expected_count = int(resp.headers["x-total-count"])
            keys = json_data.keys()

            if len(keys) != 1:
                raise ValueError("Got multiple keys")

            key = set(keys).pop()
            data = json_data[key]
            records.extend(data)
            params["offset"] += params["limit"]

        out = {record["sourcedId"]: record for record in records}

        return out


def auto_sync(force: bool = False) -> None:
    # This just ensures the singleton exists
    models.SyncConfig.get_solo()

    # The lock stops two syncs from running at once. Skipping it, rather than
    # waiting, avoids syncing again as soon as the other one finishes.
    with transaction.atomic():
        config: models.SyncConfig | None = models.SyncConfig.objects.select_for_update(
            skip_locked=True
        ).first()

        if not config:
            raise SyncAlreadyRunning()

        if not (force or config.sync_enabled):
            raise SyncNotEnabled()

        _sync(config)

        config.last_sync_time = timezone.now()
        config.save()


def _sync(config: models.SyncConfig) -> None:
    logger.info("Beginning Blackbaud sync")

    api = API()

    schools = _auto_sync(
        api,
        models.School,
        "/afe-rostr/ims/oneroster/v1p1/schools",
        _transform_schools,
    )

    courses = _auto_sync(
        api,
        models.Course,
        "/afe-rostr/ims/oneroster/v1p1/courses",
        _transform_course,
    )

    classes = _auto_sync(
        api,
        models.Class,
        "/afe-rostr/ims/oneroster/v1p1/classes",
        _get_transform_classes(schools, courses),
    )

    teachers = _auto_sync(
        api,
        models.Teacher,
        "/afe-rostr/ims/oneroster/v1p1/teachers",
        _get_transform_teachers(schools),
    )

    if config.teacher_group:
        _reconcile_teacher_group(teachers.values(), config.teacher_group)

    students = _auto_sync(
        api,
        models.Student,
        "/afe-rostr/ims/oneroster/v1p1/students",
        _get_transform_students(schools),
    )

    _sync_enrollments(api, schools, teachers, students, classes)

    logger.info("Blackbaud sync finished")


def _has_valid_email(teacher: models.Teacher) -> bool:
    try:
        validate_email(teacher.email)
    except ValidationError:
        logger.bind(teacher_id=teacher.pk).warning("Teacher has no valid email")
        return False

    return True


@traced
def _reconcile_teacher_group(
    teachers: Iterable[models.Teacher],
    group: django.contrib.auth.models.Group,
) -> None:
    """Make the group's members exactly the active teachers with a valid email"""

    teachers = [obj for obj in teachers if obj.active and _has_valid_email(obj)]

    sis_teachers_by_email = {obj.email.lower(): obj for obj in teachers if obj.active}
    users_by_email: dict[str, User] = {
        obj.email.lower(): obj
        for obj in UserModel.objects.filter(email__in=sis_teachers_by_email.keys())
    }

    # Ensure all users exist
    to_add = sis_teachers_by_email.keys() - users_by_email.keys()

    for email in to_add:
        users_by_email[email] = UserModel.objects.create(
            email=sis_teachers_by_email[email].email,
        )

    desired_group_users = {
        users_by_email[email] for email in sis_teachers_by_email.keys()
    }

    group.user_set.set(desired_group_users)


def _auto_sync[Model: models.SISModel](
    api: API,
    model: type[Model],
    endpoint: str,
    transform: Transform,
) -> dict[str, Model]:
    """Perform an auto sync"""

    sis_data = api.get(endpoint)

    return _inner_sync(model, sis_data, transform)


def _get_ids_in_use(model: type[models.SISModel]) -> set[str]:
    """The SIS IDs of the active records that it would matter to lose

    Blackbaud replaces every course, class and enrollment for each school year, and
    many students leave, so those only count until their enrollments end.
    """

    # Any, as only some of the models have the fields used below
    records: Any = model._default_manager.filter(active=True)
    current = models.StudentEnrollment.objects.filter(
        active=True, end_date__gte=timezone.localdate()
    )

    if model is models.Course:
        records = records.filter(pk__in=current.values("section__course"))
    elif model is models.Class:
        records = records.filter(pk__in=current.values("section"))
    elif model is models.Student:
        records = records.filter(pk__in=current.values("student"))
    elif model in (models.StudentEnrollment, models.TeacherEnrollment):
        records = records.filter(end_date__gte=timezone.localdate())

    return set(records.values_list("sis_id", flat=True))


def _check_deactivations(
    model: type[models.SISModel], sis_data: dict[str, Row]
) -> None:
    """Stop before a bad response from Blackbaud makes most records inactive

    Enrollments are synced last, so the saved ones still show what was in use.
    """

    if settings.BLACKBAUD_ALLOW_MASS_DEACTIVATION:
        return

    in_use = _get_ids_in_use(model)
    still_active = {
        sis_id for sis_id, row in sis_data.items() if row.get("status") == "active"
    }
    lost = len(in_use - still_active)

    if not lost:
        return

    if not sis_data or (
        lost > MIN_DEACTIVATED and lost > len(in_use) * MAX_DEACTIVATED_SHARE
    ):
        raise SyncLostRecords(
            f"This would deactivate {lost} of the {len(in_use)} "
            f"{model._meta.verbose_name_plural} in use. If that is right, run the "
            "sync once with BLACKBAUD_ALLOW_MASS_DEACTIVATION=true"
        )


@traced
def _inner_sync[Model: models.SISModel](
    model: type[Model],
    sis_data: dict[str, Row],
    transform: Transform,
) -> dict[str, Model]:
    """Perform an auto-sync using the transforms"""

    fields = model._meta.get_fields()
    many_to_many_fields = {
        field.attname  # type: ignore[union-attr]
        for field in fields
        if not field.auto_created and field.many_to_many
    }

    related_fields = {
        field.name for field in fields if not field.auto_created and field.many_to_one
    }

    def get_desired_attrs(row: Row) -> Row:
        attrs = transform(row)
        if "active" not in attrs:
            attrs["active"] = row["status"] == "active"

        if "sis_id" not in attrs:
            attrs["sis_id"] = row["sourcedId"]

        return attrs

    objs: Iterable[Model] = (
        model._default_manager.all()
        .select_related(*related_fields)
        .prefetch_related(*many_to_many_fields)
    )
    objs_by_id = {obj.sis_id: obj for obj in objs}
    _check_deactivations(model, sis_data)

    to_add = sis_data.keys() - objs_by_id.keys()
    to_remove = objs_by_id.keys() - sis_data.keys()
    matched = objs_by_id.keys() & sis_data.keys()

    for source_id in to_add:
        row = sis_data[source_id]

        try:
            desired_attrs = get_desired_attrs(row)
        except KeyError:
            logger.bind(row=row).exception(
                "exception raised when calculating user's attributes, skipping"
            )
            continue

        desired_scalar_attrs = {
            k: v for k, v in desired_attrs.items() if k not in many_to_many_fields
        }

        desired_many_to_many_attrs = {
            k: v for k, v in desired_attrs.items() if k in many_to_many_fields
        }

        obj = model(**desired_scalar_attrs)
        obj.save()
        objs_by_id[source_id] = obj

        # Now handle many to many
        for attr, desired_set in desired_many_to_many_attrs.items():
            getattr(obj, attr).set(desired_set)

    # Only soft delete
    for source_id in to_remove:
        obj = objs_by_id[source_id]
        if obj.active:
            obj.active = False
            obj.save()

    for source_id in matched:
        row = sis_data[source_id]
        obj = objs_by_id[source_id]

        try:
            desired_attrs = get_desired_attrs(row)
        except KeyError:
            logger.bind(row=row).exception(
                "exception raised when calculating user's attributes, skipping"
            )
            continue

        desired_scalar_attrs = {
            k: v for k, v in desired_attrs.items() if k not in many_to_many_fields
        }

        desired_many_to_many_attrs = {
            k: v for k, v in desired_attrs.items() if k in many_to_many_fields
        }

        do_save = False
        for attr, desired_value in desired_scalar_attrs.items():
            if attr in many_to_many_fields:
                continue
            current_value = getattr(obj, attr)
            if current_value != desired_value:
                setattr(obj, attr, desired_value)
                do_save = True

        if do_save:
            obj.save()

        for attr, desired_value in desired_many_to_many_attrs.items():
            current_value = getattr(obj, attr).all()
            if set(current_value) != set(desired_value):
                getattr(obj, attr).set(desired_value)

    return objs_by_id


@traced
def _sync_enrollments(
    api: API,
    schools: dict[str, models.School],
    teachers: dict[str, models.Teacher],
    students: dict[str, models.Student],
    classes: dict[str, models.Class],
) -> None:
    data = api.get("/afe-rostr/ims/oneroster/v1p1/enrollments")

    student_data = {k: v for k, v in data.items() if v["role"] == "student"}
    teacher_data = {k: v for k, v in data.items() if v["role"] == "teacher"}

    _inner_sync(
        models.TeacherEnrollment,
        teacher_data,
        _get_transform_teacher_enrollments(
            teachers,
            classes,
            schools,
        ),
    )

    _inner_sync(
        models.StudentEnrollment,
        student_data,
        _get_transform_student_enrollments(
            students,
            classes,
            schools,
        ),
    )


def _transform_schools(row: Row) -> Row:
    return {
        "name": row["name"],
    }


def _transform_course(row: Row) -> Row:
    return {
        "title": row["title"],
    }


def _get_transform_teachers(schools: dict[str, models.School]) -> Transform:
    def inner(row: Row) -> Row:
        return {
            "given_name": row["givenName"],
            "family_name": row["familyName"],
            "email": row["email"],
            "schools": [schools[org["sourcedId"]] for org in row["orgs"]],
        }

    return inner


def _get_transform_students(schools: dict[str, models.School]) -> Transform:
    def inner(row: Row) -> Row:
        return {
            "given_name": row["givenName"],
            "family_name": row["familyName"],
            "email": row["email"],
            "grade": row["metadata"]["grade"],
            "schools": [schools[org["sourcedId"]] for org in row["orgs"]],
        }

    return inner


def _get_transform_classes(
    schools: dict[str, models.School],
    courses: dict[str, models.Course],
) -> Transform:
    def inner(row: Row) -> Row:
        return {
            "title": row["title"],
            "school": schools[row["school"]["sourcedId"]],
            "course": courses[row["course"]["sourcedId"]],
        }

    return inner


def _get_transform_student_enrollments(
    students: dict[str, models.Student],
    classes: dict[str, models.Class],
    schools: dict[str, models.School],
) -> Transform:
    def inner(row: Row) -> Row:
        return {
            "student": students[row["user"]["sourcedId"]],
            "section": classes[row["class"]["sourcedId"]],
            "school": schools[row["school"]["sourcedId"]],
            # Parsed, so that an unchanged date compares equal to the saved one
            "begin_date": parse_date(row["beginDate"]),
            "end_date": parse_date(row["endDate"]),
        }

    return inner


def _get_transform_teacher_enrollments(
    teachers: dict[str, models.Teacher],
    classes: dict[str, models.Class],
    schools: dict[str, models.School],
) -> Transform:
    def inner(row: Row) -> Row:
        return {
            "teacher": teachers[row["user"]["sourcedId"]],
            "section": classes[row["class"]["sourcedId"]],
            "school": schools[row["school"]["sourcedId"]],
            # Parsed, so that an unchanged date compares equal to the saved one
            "begin_date": parse_date(row["beginDate"]),
            "end_date": parse_date(row["endDate"]),
        }

    return inner


def encode_token(key: str, secret: str) -> str:
    to_encode = f"{key}:{secret}"
    encoded = b64encode(to_encode.encode("ascii")).decode("ascii")
    return encoded
