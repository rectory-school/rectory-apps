"""Fixtures for the end-to-end tests, which drive the site in a real browser

The site is served by pytest-django's live_server, from the test database. A test
fails on any JavaScript error, or any request that the site answers with an error.
"""

import os
import re
from collections.abc import Callable
from pathlib import Path

import pytest
from playwright.sync_api import ConsoleMessage, Page, Response

# Playwright's synchronous API runs an event loop on this thread, which Django
# otherwise takes to mean that the ORM is being used from async code
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")


@pytest.fixture(autouse=True)
def plain_static_files(settings):
    """Serve static files from the source tree, without collectstatic

    live_server serves them itself, and can't find the hashed names that the
    production storage puts in pages.
    """

    settings.STORAGES = {
        **settings.STORAGES,
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        },
    }


@pytest.fixture()
def page(page: Page):
    problems: list[str] = []

    def console(message: ConsoleMessage) -> None:
        if message.type == "error":
            problems.append(f"console: {message.text}")

    def response(received: Response) -> None:
        if received.status >= 400:
            problems.append(f"{received.status}: {received.url}")

    page.on("pageerror", lambda error: problems.append(f"page: {error}"))
    page.on("console", console)
    page.on("response", response)
    # A step that hasn't happened in ten seconds isn't going to
    page.set_default_timeout(10_000)

    yield page

    assert not problems


@pytest.fixture(scope="session")
def screenshot_dir(pytestconfig: pytest.Config) -> Path:
    # pytest-playwright empties the output directory at the start of each run
    return Path(pytestconfig.getoption("--output")) / "screenshots"


@pytest.fixture()
def screenshot(
    page: Page, screenshot_dir: Path, request: pytest.FixtureRequest
) -> Callable[[str], None]:
    """Save the whole page, under a name that stays the same from run to run"""

    test_name = re.sub(r"\W+", "-", request.node.originalname).strip("-")

    def take(name: str) -> None:
        page.screenshot(
            path=screenshot_dir / f"{test_name}--{name}.png",
            full_page=True,
            animations="disabled",
        )

    return take
