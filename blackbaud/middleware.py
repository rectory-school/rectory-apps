from collections.abc import Callable

from django.http import HttpRequest, HttpResponse
from django.utils.functional import SimpleLazyObject

from blackbaud.models import Student, Teacher


class AcademicRequestMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        def get_student() -> Student | None:
            if request.user.is_anonymous:
                return None

            return Student.objects.filter(email=request.user.email).first()

        def get_teacher() -> Teacher | None:
            if request.user.is_anonymous:
                return None

            return Teacher.objects.filter(email=request.user.email).first()

        # setattr, as these aren't attributes HttpRequest is declared with
        setattr(request, "student", SimpleLazyObject(get_student))
        setattr(request, "teacher", SimpleLazyObject(get_teacher))

        return self.get_response(request)
