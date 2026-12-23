"""Base class for the commands that run as scheduled jobs"""

from typing import Any

from django.core.management.base import BaseCommand
from loguru import logger
from opentelemetry import trace

from core import telemetry

tracer = trace.get_tracer(__name__)


class JobCommand(BaseCommand):
    """Tags every log line with the job, and logs failures rather than printing them"""

    def execute(self, *args: Any, **options: Any) -> str | None:
        job = type(self).__module__.rsplit(".", 1)[-1]
        telemetry.setup()

        with logger.contextualize(job=job):
            with tracer.start_as_current_span(f"job.{job}") as span:
                try:
                    return super().execute(*args, **options)
                except Exception as e:
                    # Under call_command, the caller handles the exception, and
                    # the span records it on the way past
                    # Set by Django, but missing from the stubs
                    if not self._called_from_command_line:  # type: ignore[attr-defined]
                        raise

                    # SystemExit goes past the span unnoticed, so record it here
                    span.record_exception(e)
                    span.set_status(trace.StatusCode.ERROR, type(e).__name__)
                    logger.exception("Job failed")
                    raise SystemExit(1) from None
