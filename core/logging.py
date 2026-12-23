"""All logging goes through Loguru, to a single sink on stdout.

In code, use Loguru's logger. Keep the message constant, and put values in bound
fields so they can be searched on:

    from loguru import logger

    logger.bind(message_id=message.pk).info("Message sent")

Libraries that use the standard library's logging are routed into the same sink.

LOG_FORMAT is "json" or "console", and defaults to "console" when DEBUG is set.
LOG_LEVEL defaults to "INFO".

The sink doesn't use enqueue=True: each process writes to stdout itself, and
there is no sink shared between threads of control that Loguru needs to queue.

When telemetry is on, log lines are also sent over OTLP. See core/telemetry.py.
"""

import logging
import sys
from types import FrameType, TracebackType
from typing import TYPE_CHECKING

import environ
from gunicorn.config import Config
from gunicorn.glogging import Logger
from loguru import logger

from core import telemetry

if TYPE_CHECKING:
    from loguru import Record

env = environ.Env()


class InterceptHandler(logging.Handler):
    """Sends standard library log records to Loguru

    Adapted from the recipe in Loguru's documentation.
    """

    def emit(self, record: logging.LogRecord) -> None:
        # A bad log call is reported, rather than raised into the code that made it
        try:
            self._forward(record)
        except Exception:
            self.handleError(record)

    def _forward(self, record: logging.LogRecord) -> None:
        try:
            level: str | int = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno

        # Skip the logging module's frames, so the caller is reported
        frame: FrameType | None = sys._getframe()
        depth = 0
        skipped = (__file__, logging.__file__)
        while frame and (depth == 0 or frame.f_code.co_filename in skipped):
            frame = frame.f_back
            depth += 1

        message = record.getMessage()

        def set_name(logged: Record) -> None:
            logged["name"] = record.name

        logger.patch(set_name).opt(depth=depth, exception=record.exc_info).log(
            level, message
        )


def _write(message: str) -> None:
    # Looked up on each write, so that redirecting stdout also redirects logs
    sys.stdout.write(message)
    sys.stdout.flush()


def _console_format(record: Record) -> str:
    extra = " <dim>{extra}</dim>" if record["extra"] else ""

    return (
        "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> "
        "<level>{level: <8}</level> "
        "<cyan>{name}:{function}:{line}</cyan> "
        "<level>{message}</level>" + extra + "\n{exception}"
    )


def _log_uncaught(
    exc_type: type[BaseException],
    value: BaseException,
    traceback: TracebackType | None,
) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, value, traceback)
        return

    logger.opt(exception=(exc_type, value, traceback)).critical("Uncaught exception")


def log_level() -> int:
    """LOG_LEVEL as a number, since the two libraries don't share all the names"""

    name = env.str("LOG_LEVEL", default="INFO").upper()

    try:
        return logger.level({"WARN": "WARNING", "FATAL": "CRITICAL"}.get(name, name)).no
    except ValueError:
        raise ValueError(f"LOG_LEVEL is not a known level: {name!r}") from None


def configure_logging() -> None:
    """Set up the Loguru sink. This doesn't need Django to be set up."""

    debug = env.bool("DEBUG", default=False)
    log_format = env.str("LOG_FORMAT", default="console" if debug else "json")

    if log_format not in ("json", "console"):
        raise ValueError(f"LOG_FORMAT must be json or console, not {log_format!r}")

    # Tracebacks with variable values could include student data or secrets,
    # so they are only for local development
    local = debug and not env.bool("HOSTED_ENVIRONMENT", default=False)

    logger.remove()
    logger.configure(patcher=telemetry.add_trace_ids)

    if log_format == "json":
        logger.add(
            _write,
            level=log_level(),
            format="{message}",
            serialize=True,
            backtrace=local,
            diagnose=local,
        )
    else:
        logger.add(
            _write,
            level=log_level(),
            format=_console_format,
            colorize=sys.stdout.isatty(),
            backtrace=local,
            diagnose=local,
        )

    telemetry.add_log_sink(log_level())

    # Without these, warnings and crashes are printed to stderr as plain text
    logging.captureWarnings(True)
    sys.excepthook = _log_uncaught


class GunicornLogger(Logger):
    """Routes gunicorn's own logs into Loguru

    The gunicorn master process never loads the Django settings, so this has to
    set up logging itself.
    """

    def setup(self, cfg: Config) -> None:
        super().setup(cfg)
        configure_logging()
        logging.basicConfig(
            handlers=[InterceptHandler()], level=log_level(), force=True
        )

        for log in (self.error_log, self.access_log):
            log.handlers.clear()
            log.propagate = True
