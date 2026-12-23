"""
A pytest plugin that lists failing tests on the GitHub Actions run's summary page.

It does nothing unless GITHUB_STEP_SUMMARY is set, as it is in every Actions step.
"""

import html
import os

# Imported at runtime, as pytest evaluates the hooks' annotations
from pytest import CollectReport, TerminalReporter, TestReport

# GitHub rejects a step's whole summary if it is over 1 MiB
MAX_SUMMARY_BYTES = 1_000_000
# The end of a traceback says what went wrong, so the start is what gets cut
MAX_TRACEBACK_CHARS = 20_000


def _entry(report: TestReport | CollectReport) -> str:
    name = html.escape(report.nodeid)

    # Errors outside the test itself happen while collecting, setting up or
    # tearing down
    if report.when != "call":
        name += f" ({report.when} error)"

    traceback = report.longreprtext
    if len(traceback) > MAX_TRACEBACK_CHARS:
        traceback = "[truncated]\n" + traceback[-MAX_TRACEBACK_CHARS:]

    return (
        f"<details>\n<summary><code>{name}</code></summary>\n\n"
        f"<pre>{html.escape(traceback)}</pre>\n\n</details>\n\n"
    )


def pytest_terminal_summary(terminalreporter: TerminalReporter) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    reports = [
        *terminalreporter.stats.get("failed", []),
        *terminalreporter.stats.get("error", []),
    ]

    if not path or not reports:
        return

    summary = f"## Failing tests ({len(reports)})\n\n"
    for index, report in enumerate(reports):
        entry = _entry(report)
        if len((summary + entry).encode()) > MAX_SUMMARY_BYTES:
            summary += f"{len(reports) - index} more not shown; see the job log.\n"
            break
        summary += entry

    with open(path, "a", encoding="utf-8") as file:
        file.write(summary)
