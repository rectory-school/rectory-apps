from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Any, NamedTuple

import premailer
from django.conf import settings
from django.db import transaction
from django.template.loader import TemplateDoesNotExist, render_to_string
from django.utils import timezone
from loguru import logger

from blackbaud.advising import get_advisees, get_advisees_by_advisors
from blackbaud.models import Student, Teacher
from core.tracing import traced
from enrichment.models import (
    EmailConfig,
    Slot,
)
from enrichment.models import RelatedAddress as DefaultAddress
from enrichment.slots import (
    CurrentSelection,
    GridGenerator,
    GridSlot,
    GridStudent,
    GridTeacher,
    RosterEntry,
    SlotID,
    StudentID,
)
from enrichment.weeks import get_monday
from stored_mail.models import ExtraHeader, OutgoingMessage, RelatedAddress

BASE_URL: str = settings.EMAIL_BASE_URL


class AddressPair(NamedTuple):
    name: str
    address: str


class OutgoingEmail(NamedTuple):
    cfg: EmailConfig
    template_name: str
    context: dict[str, Any]
    subject: str
    to_addresses: set[AddressPair] = set()
    cc_addresses: set[AddressPair] = set()
    bcc_addresses: set[AddressPair] = set()
    reply_to_addresses: set[AddressPair] = set()

    @property
    def message_text(self) -> str:
        full_template_name = f"enrichment/email/{self.template_name}.txt"
        return render_to_string(full_template_name, self.context)

    @property
    def message_html(self) -> str | None:
        full_template_name = f"enrichment/email/{self.template_name}.html"
        try:
            rendered = render_to_string(full_template_name, self.context)
            transformed = premailer.transform(rendered)
            return transformed
        except TemplateDoesNotExist:
            return None

    def create_outgoing_message(self) -> OutgoingMessage:
        """Create and return the outgoing message. This function
        count not be implemented as returning an unsaved object
        since the to, cc, bcc, and reply-to objects are foreign keys"""

        outgoing_message = OutgoingMessage()
        outgoing_message.from_name = self.cfg.from_name
        outgoing_message.from_address = self.cfg.from_address
        outgoing_message.subject = self.subject
        outgoing_message.text = self.message_text
        outgoing_message.html = self.message_html or ""
        outgoing_message.discard_after = timezone.now() + timedelta(days=1)
        outgoing_message.save()

        # Get the base addresses from the passed in variables
        pair_types = {
            "to": set(self.to_addresses),
            "cc": set(self.cc_addresses),
            "bcc": set(self.bcc_addresses),
            "reply-to": set(self.reply_to_addresses),
        }

        # Add on the default addresses
        for default_address in self.cfg.addresses.all():
            assert isinstance(default_address, DefaultAddress)

            pair_types[default_address.field].add(
                AddressPair(
                    name=default_address.name,
                    address=default_address.address,
                )
            )

        for field, address_pairs in pair_types.items():
            for pair in deduplicate_address_pairs(address_pairs):
                related_address = RelatedAddress()
                related_address.message = outgoing_message
                related_address.field = field
                related_address.name = pair.name
                related_address.address = pair.address
                related_address.save()
                del related_address

        ExtraHeader.objects.create(
            message=outgoing_message, key="X-Email-Config-Id", value=f"{self.cfg.pk}"
        )
        return outgoing_message


def _unassigned_by_slot(
    slots: set[Slot], students: set[Student]
) -> dict[Slot, set[Student]]:
    """Get the students without a valid signup for each slot, in date order"""

    ordered_slots = sorted(slots, key=lambda obj: (obj.date, obj.pk))
    students_by_id = {student.pk: student for student in students}
    grid = GridGenerator(None, ordered_slots, list(students))

    return {
        slot: {
            students_by_id[obj.id]
            for obj in grid.unassigned_by_slot[grid.slots_by_id[SlotID(slot.pk)]]
        }
        for slot in ordered_slots
    }


def unassigned_admin(cfg: EmailConfig, slots: set[Slot]) -> Iterable[OutgoingEmail]:
    """Generate report for unassigned advisees to admins"""

    advisees_by_advisor = get_advisees_by_advisors()

    all_students: set[Student] = set().union(*advisees_by_advisor.values())

    unassigned_by_slot = _unassigned_by_slot(slots, all_students)
    unassigned_students = set().union(*unassigned_by_slot.values())

    organized: list[tuple[Slot, list[tuple[Teacher, list[Student]]]]] = []

    # Organize into slot/advisor
    for slot in sorted(slots, key=lambda slot: slot.date):
        organized_slot: list[tuple[Teacher, list[Student]]] = []

        teachers = sorted(
            advisees_by_advisor.keys(),
            key=lambda teacher: (teacher.family_name, teacher.given_name),
        )

        for teacher in teachers:
            advisees = advisees_by_advisor[teacher]
            unassigned_advisees = sorted(
                unassigned_by_slot[slot] & advisees,
                key=lambda student: student.sort_key,
            )

            if unassigned_advisees:
                organized_slot.append((teacher, unassigned_advisees))

        organized.append((slot, organized_slot))

    context = {
        "count": len(unassigned_students),
        "base_url": BASE_URL,
        # The first week with someone to assign
        "week": get_monday(
            min(
                (slot.date for slot, rows in organized if rows),
                default=min(slot.date for slot in slots),
            )
        ),
        "slots": organized,
    }

    yield OutgoingEmail(
        cfg=cfg,
        template_name="unassigned_admin",
        context=context,
        subject=f"Unassigned advisee report: {len(unassigned_students)} total",
    )


def unassigned_advisor(cfg: EmailConfig, slots: set[Slot]) -> Iterable[OutgoingEmail]:
    """Generate reports for unassigned advisees to advisors"""

    data = get_advisees_by_advisors()
    all_students: set[Student] = set().union(*data.values())
    unassigned_by_slot = _unassigned_by_slot(slots, all_students)

    for advisor, advisees in data.items():
        if email := _unassigned_for_advisor(cfg, advisor, advisees, unassigned_by_slot):
            yield email


def _unassigned_for_advisor(
    cfg: EmailConfig,
    advisor: Teacher,
    advisees: set[Student],
    unassigned_by_slot: dict[Slot, set[Student]],
) -> OutgoingEmail | None:
    context_dict = {
        slot: unassigned & advisees
        for slot, unassigned in unassigned_by_slot.items()
        if unassigned & advisees
    }

    if not context_dict:
        return None

    unassigned_students = set().union(*context_dict.values())

    context_list = [
        (
            slot,
            sorted(students, key=lambda s: (s.family_name, s.nickname, s.given_name)),
        )
        for (slot, students) in context_dict.items()
    ]

    context = {
        "advisor": advisor,
        "deadline": min(slot.editable_until for slot in unassigned_by_slot)
        - timedelta(hours=1),
        "count": len(unassigned_students),
        "base_url": BASE_URL,
        "week": get_monday(min(slot.date for slot in context_dict)),
        "slots": context_list,
    }

    return OutgoingEmail(
        cfg=cfg,
        template_name="unassigned_advisor",
        context=context,
        subject="You have unassigned advisees",
        to_addresses={AddressPair(advisor.full_name, advisor.email)},
    )


def all_signups(cfg: EmailConfig, slots: set[Slot]) -> Iterable[OutgoingEmail]:
    students_by_id: dict[int, Student] = {
        pair.student.pk: pair.student for pair in get_advisees()
    }

    grid = GridGenerator(
        None,
        sorted(slots, key=lambda obj: obj.date),
        sorted(students_by_id.values(), key=lambda obj: obj.pk),
    )

    context = {"slots": list(grid.roster.items())}

    yield OutgoingEmail(
        cfg=cfg,
        template_name="all_signups",
        context=context,
        subject="Enrichment signups",
    )


def advisee_signups(cfg: EmailConfig, slots: set[Slot]) -> Iterable[OutgoingEmail]:
    """Personalized emails to every advisee"""

    ordered_slots = sorted(slots, key=lambda obj: obj.date)
    advisee_pairs = get_advisees()
    advisors_by_advisee: dict[Student, set[Teacher]] = {}

    for pair in advisee_pairs:
        if pair.student not in advisors_by_advisee:
            advisors_by_advisee[pair.student] = set()

        advisors_by_advisee[pair.student].add(pair.teacher)

    grid = GridGenerator(None, ordered_slots, list(advisors_by_advisee.keys()))

    for advisee in advisors_by_advisee.keys():
        organized: list[tuple[GridSlot, CurrentSelection | None]] = []
        grid_student = grid.students_by_id[StudentID(advisee.pk)]

        for slot in ordered_slots:
            grid_slot = grid.slots_by_id[SlotID(slot.pk)]
            key = (grid_student, grid_slot)
            selection = grid.grid_row_slots[key].valid_selection

            if selection and selection.current_option.suppress_emails:
                continue

            organized.append((grid_slot, selection))

        if not organized:
            continue

        dates = sorted({grid_slot.date for grid_slot, _ in organized})
        subject_dates = comma_format_list([d.strftime("%A, %B %d") for d in dates])

        to_pair = AddressPair(advisee.display_name, advisee.email)
        reply_to_pairs = {
            AddressPair(t.full_name, t.email) for t in advisors_by_advisee[advisee]
        }
        yield OutgoingEmail(
            cfg=cfg,
            template_name="advisee_signups",
            context={"student": advisee, "slots": organized},
            subject=f"Enrichment assignment for {subject_dates}",
            to_addresses={to_pair},
            reply_to_addresses=reply_to_pairs,
        )


def advisor_signups(cfg: EmailConfig, slots: set[Slot]) -> Iterable[OutgoingEmail]:
    """Personalized emails to every advisor"""

    ordered_slots = sorted(slots, key=lambda obj: obj.date)
    advisees_by_advisors = get_advisees_by_advisors()
    students: set[Student] = set()

    for advisor_students in advisees_by_advisors.values():
        students.update(advisor_students)

    grid = GridGenerator(None, ordered_slots, list(students))

    dates = sorted({obj.date for obj in slots})
    subject_dates = comma_format_list([d.strftime("%A, %B %d") for d in dates])
    subject = f"Advisee enrichment assignment for {subject_dates}"

    for advisor, advisor_students in advisees_by_advisors.items():
        out: list[
            tuple[GridSlot, list[tuple[GridStudent, CurrentSelection | None]]]
        ] = []

        for grid_slot in grid.slots:
            rows: list[tuple[GridStudent, CurrentSelection | None]] = []
            for advisee in advisor_students:
                grid_student = grid.students_by_id[StudentID(advisee.pk)]
                key = (grid_student, grid_slot)
                signup = grid.grid_row_slots[key]
                rows.append((grid_student, signup.valid_selection))
            out.append((grid_slot, rows))

        to_pair = AddressPair(advisor.full_name, advisor.email)

        yield OutgoingEmail(
            cfg=cfg,
            template_name="advisor_signups",
            context={"slots": out, "advisor": advisor},
            subject=subject,
            to_addresses={to_pair},
        )


def facilitator_signups(cfg: EmailConfig, slots: set[Slot]) -> Iterable[OutgoingEmail]:
    """Personalized emails to every facilitator"""

    # If the job hasn't run in a while for any reason, we want to make sure we are not
    # sending old garbage e-mails. Suppress slots that were in the past.

    slots = {slot for slot in slots if slot.date >= timezone.now().date()}

    if not slots:
        logger.warning("got a facilitator signup call with no valid slots")
        return

    ordered_slots = sorted(slots, key=lambda obj: obj.date)
    students = {pair.student for pair in get_advisees()}
    grid = GridGenerator(None, ordered_slots, list(students))

    dates = sorted({obj.date for obj in slots})
    subject_dates = comma_format_list([d.strftime("%A, %B %d") for d in dates])
    subject = f"Students coming for enrichment on {subject_dates}"

    for signup in grid.invalid_signups:
        logger.bind(
            slot_id=signup.slot.id,
            option_id=signup.option.id,
            student_id=signup.student.id,
        ).warning("skipping signup for unavailable option")

    # The roster includes options without any students, since
    # a teacher still gets an email if there are no signups
    entries_by_teacher: dict[GridTeacher, list[RosterEntry]] = {}
    for entries in grid.roster.values():
        for entry in entries:
            if entry.option.suppress_emails:
                continue

            entries_by_teacher.setdefault(entry.option.teacher, []).append(entry)

    for teacher, teacher_entries in entries_by_teacher.items():
        context = {"teacher": teacher, "entries": teacher_entries}

        yield OutgoingEmail(
            cfg=cfg,
            template_name="facilitator_signups",
            context=context,
            subject=subject,
            to_addresses={AddressPair(teacher.name, teacher.email)},
        )


def get_outgoing_messages(cfg: EmailConfig, date: date) -> Iterable[OutgoingEmail]:
    start_date = date + timedelta(days=cfg.start)
    end_date = date + timedelta(days=cfg.end)
    slots = set(Slot.objects.filter(date__gte=start_date, date__lte=end_date))

    if not slots:
        return

    callable_map = {
        "unassigned_advisor": unassigned_advisor,
        "unassigned_admin": unassigned_admin,
        "all_signups": all_signups,
        "advisee_signups": advisee_signups,
        "advisor_signups": advisor_signups,
        "facilitator_signups": facilitator_signups,
    }

    func = callable_map[cfg.report]
    yield from func(cfg, slots)


@traced
def execute_job(cfg: EmailConfig, date: date) -> None:
    outgoing = get_outgoing_messages(cfg, date)

    for msg in outgoing:
        msg.create_outgoing_message()

    cfg.last_sent = timezone.now()
    cfg.save()


@traced
def queue_due_reports(now: datetime) -> int:
    """Queue every report that is due, and return how many failed"""

    failed = 0
    pks = EmailConfig.objects.filter(enabled=True).values_list("pk", flat=True)

    for pk in list(pks):
        try:
            # The exception has to leave the atomic block for the messages
            # created before the failure to be rolled back. Otherwise they
            # would be sent, and then created again on the next tick.
            with transaction.atomic():
                cfg = EmailConfig.objects.select_for_update().get(pk=pk)
                send_at = cfg.next_send(now)

                if send_at and send_at <= now:
                    logger.bind(config_id=pk, report=cfg.report).info("Queueing report")
                    execute_job(cfg, send_at.date())
        except Exception:
            logger.bind(config_id=pk).exception("Unable to queue report")
            failed += 1

    return failed


def comma_format_list(elems: list[str]) -> str:
    if not elems:
        return ""

    if len(elems) == 1:
        return elems[0]

    if len(elems) == 2:
        return f"{elems[0]} and {elems[1]}"

    comma_parts = ", ".join(elems[0:-1])
    return f"{comma_parts}, and {elems[-1]}"


def deduplicate_address_pairs(pairs: Iterable[AddressPair]) -> set[AddressPair]:
    seen: set[str] = set()
    out: set[AddressPair] = set()

    for pair in pairs:
        if pair.address.lower() in seen:
            continue

        out.add(pair)
        seen.add(pair.address.lower())

    return out
