"""Assigning advisees in the browser, through to the reports that follow"""

from datetime import datetime, time

from django.core.management import call_command
from openpyxl import load_workbook
from playwright.sync_api import Locator, Page, expect

from accounts.models import User
from e2e.school import PASSWORD, School, build_school, email_every_report
from enrichment.models import EMAIL_REPORT_CHOICES, EmailConfig
from stored_mail.models import OutgoingMessage


def log_in(page: Page, base_url: str, user: User) -> None:
    page.context.clear_cookies()
    page.goto(f"{base_url}/accounts/login/")
    page.get_by_label("Email").fill(user.email)
    page.get_by_label("Password").fill(PASSWORD)
    page.get_by_role("button", name="Submit").click()


def cell(page: Page, student: str, column: int) -> Locator:
    """One student's assignment for one of the week's slots"""

    row = page.get_by_role("row").filter(has_text=student)
    return row.locator(".slot-grid-item").nth(column)


def assign(page: Page, item: Locator, option: str) -> None:
    item.click()

    with page.expect_response("**/enrichment/assign/save/") as saved:
        page.locator(".ts-dropdown").get_by_role("option", name=option).click()

    assert saved.value.json() == {"success": True}
    expect(item).to_contain_text(option)


def report_of(message: OutgoingMessage) -> str:
    """Which report queued an email"""

    config_id = message.extra_headers.get(key="X-Email-Config-Id").value
    return EmailConfig.objects.get(pk=config_id).report


def queued() -> dict[tuple[str, str], str]:
    """The text of each queued email, by report and recipient"""

    out: dict[tuple[str, str], str] = {}

    for message in OutgoingMessage.objects.all():
        for recipient in message.addresses.filter(field="to"):
            key = (report_of(message), recipient.address)
            assert key not in out
            out[key] = message.text

    return out


def test_assignments_reach_the_reports(
    page: Page, live_server, screenshot, settings, tmp_path, transactional_db
):
    # Stop at the queue, as sending isn't part of this
    settings.STORED_MAIL_SEND_ENABLED = False
    school: School = build_school()
    base_url = live_server.url

    # The advisor assigns everything but one slot of one student
    log_in(page, base_url, school.advisor)
    page.get_by_role("link", name="Change week").click()
    page.get_by_role("link", name="Next week").click()
    page.get_by_role("link", name="My advisees").click()

    assign(page, cell(page, "Grace Hopper", 0), "Katherine Johnson")
    assign(page, cell(page, "Grace Hopper", 1), "Edsger Dijkstra")
    assign(page, cell(page, "Alan Turing", 0), "Edsger Dijkstra")
    screenshot("advisor-grid")

    page.reload()
    expect(cell(page, "Grace Hopper", 0)).to_contain_text("Katherine Johnson")
    expect(cell(page, "Grace Hopper", 1)).to_contain_text("Edsger Dijkstra")
    expect(cell(page, "Alan Turing", 0)).to_contain_text("Edsger Dijkstra")
    expect(cell(page, "Alan Turing", 1)).to_contain_text("No assignment")

    # The office sees the same choices in the reports
    log_in(page, base_url, school.office)
    page.get_by_role("link", name="Next week").click()
    page.get_by_role("link", name="Student destinations").click()
    expect(page.get_by_role("row").filter(has_text="Grace Hopper")).to_have_text(
        [
            r"Grace Hopper Katherine Johnson in Library",
            r"Grace Hopper Edsger Dijkstra in Gym",
        ]
    )
    expect(page.get_by_role("row").filter(has_text="Alan Turing").last).to_contain_text(
        "Unassigned"
    )
    screenshot("student-destinations")

    page.get_by_role("link", name="Rectory Enrichment").click()
    page.get_by_role("link", name="Location rosters").click()
    expect(page.get_by_role("heading", name="Katherine Johnson")).to_have_count(2)
    screenshot("location-rosters")

    with page.expect_download() as download:
        page.get_by_role("link", name="Export to Excel").click()

    path = tmp_path / download.value.suggested_filename
    download.value.save_as(path)
    rows = list(load_workbook(path)["Rosters"].iter_rows(min_row=2, values_only=True))
    # Excel has no dates, only times at midnight
    monday, wednesday = (
        datetime.combine(slot.date, time())
        for slot in (school.monday, school.wednesday)
    )
    assert rows == [
        (monday, "Edsger Dijkstra", "Gym", "Alan Turing"),
        (monday, "Katherine Johnson", "Library", "Grace Hopper"),
        (wednesday, "Edsger Dijkstra", "Gym", "Grace Hopper"),
    ]

    # The hourly job queues every report
    email_every_report()
    call_command("tick")
    emails = queued()

    assert {report for report, _ in emails} == {r for r, _ in EMAIL_REPORT_CHOICES}
    assert set(emails) == {
        ("advisee_signups", "grace.hopper@students.example.org"),
        ("advisee_signups", "alan.turing@students.example.org"),
        ("advisor_signups", "ada.lovelace@example.org"),
        ("unassigned_advisor", "ada.lovelace@example.org"),
        ("unassigned_admin", "office@example.org"),
        ("all_signups", "office@example.org"),
        ("facilitator_signups", "katherine.johnson@example.org"),
        ("facilitator_signups", "edsger.dijkstra@example.org"),
    }

    grace = emails["advisee_signups", "grace.hopper@students.example.org"]
    assert "is with Katherine Johnson in Library" in grace
    assert "is with Edsger Dijkstra in Gym" in grace

    alan = emails["advisee_signups", "alan.turing@students.example.org"]
    assert "is with Edsger Dijkstra in Gym" in alan
    assert "You were not assigned" in alan

    advisor = emails["advisor_signups", "ada.lovelace@example.org"]
    assert "Grace Hopper: Katherine Johnson in Library" in advisor
    assert "Alan Turing: Unassigned" in advisor

    reminder = emails["unassigned_advisor", "ada.lovelace@example.org"]
    assert "Alan Turing" in reminder
    assert "Grace Hopper" not in reminder

    office = emails["unassigned_admin", "office@example.org"]
    assert "There is one advisee" in office
    assert "Alan Turing" in office

    everything = emails["all_signups", "office@example.org"]
    assert "Katherine Johnson: 1 student in Library" in everything
    assert "Edsger Dijkstra: 1 student in Gym" in everything

    library = emails["facilitator_signups", "katherine.johnson@example.org"]
    assert "Grace Hopper" in library
    assert "Alan Turing" not in library

    gym = emails["facilitator_signups", "edsger.dijkstra@example.org"]
    assert "Alan Turing" in gym
    assert "Grace Hopper" in gym

    # The emails as they would look, for the screenshots. Last, as loading them
    # leaves the site.
    # One of each is enough
    messages = OutgoingMessage.objects.exclude(html="").order_by("pk")
    for report, message in {report_of(obj): obj for obj in messages}.items():
        page.set_content(message.html)
        screenshot(f"email-{report}")

    # A second run sends nothing more
    call_command("tick")
    assert OutgoingMessage.objects.count() == len(emails)
