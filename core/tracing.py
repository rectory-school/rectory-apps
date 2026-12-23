"""A decorator that gives a function a span of its own

This only uses the OpenTelemetry API, so it does nothing until core.telemetry
turns telemetry on.
"""

from collections.abc import Callable
from functools import wraps
from inspect import isasyncgenfunction, iscoroutinefunction, isgeneratorfunction

from opentelemetry import trace

tracer = trace.get_tracer(__name__)


def traced[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Run each call in a span named for the function, such as "app.module.Class.method"

    Arguments and return values are left out, as they can hold details about people.
    """

    # Calling one of these returns before its body runs, so the span would time
    # nothing
    if (
        isgeneratorfunction(func)
        or iscoroutinefunction(func)
        or isasyncgenfunction(func)
    ):
        raise TypeError(f"{func.__qualname__} can't be traced")

    # Worked out once, when the function is defined
    name = f"{func.__module__}.{func.__qualname__}"

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        with tracer.start_as_current_span(name):
            return func(*args, **kwargs)

    return wrapper
