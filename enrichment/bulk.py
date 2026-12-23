"""Assign several students to one option across many slots at once"""

from datetime import date
from enum import StrEnum
from hashlib import sha256
from typing import NamedTuple

from django.db import transaction
from django.utils import timezone

from accounts.models import User
from blackbaud.models import Student
from core.tracing import traced
from enrichment.models import Option, Signup, Slot
from enrichment.slots import (
    CurrentSelection,
    GridGenerator,
    GridRowSlot,
    GridSlot,
    GridStudent,
)


class Outcome(StrEnum):
    """What a bulk assignment does with one student on one slot"""

    ADD = "add"
    REPLACE = "replace"
    LOCK = "lock"

    # Outcomes that leave the signup alone
    UNCHANGED = "unchanged"
    KEPT = "kept"
    LOCKED = "locked"
    CLOSED = "closed"
    UNAVAILABLE = "unavailable"

    @property
    def is_change(self) -> bool:
        return self in (Outcome.ADD, Outcome.REPLACE, Outcome.LOCK)


class Item(NamedTuple):
    slot: GridSlot
    student: GridStudent
    outcome: Outcome
    previous: CurrentSelection | None


class Plan(NamedTuple):
    items: list[Item]

    def of(self, *outcomes: Outcome) -> list[Item]:
        return [item for item in self.items if item.outcome in outcomes]

    @property
    def changes(self) -> list[Item]:
        return [item for item in self.items if item.outcome.is_change]

    @property
    def additions(self) -> list[Item]:
        return self.of(Outcome.ADD)

    @property
    def replacements(self) -> list[Item]:
        return self.of(Outcome.REPLACE)

    @property
    def locks(self) -> list[Item]:
        return self.of(Outcome.LOCK)

    @property
    def skipped(self) -> list[Item]:
        return [item for item in self.items if not item.outcome.is_change]

    @property
    def fingerprint(self) -> str:
        """Changes whenever what would be saved, or what it replaces, does"""

        changes = ",".join(
            f"{item.slot.id}:{item.student.id}:{item.outcome}:"
            f"{item.previous.current_option.id if item.previous else ''}"
            for item in self.changes
        )
        return sha256(changes.encode()).hexdigest()


class BulkAssignment(NamedTuple):
    user: User
    option: Option
    students: list[Student]
    slots: list[Slot]
    admin_lock: bool
    replace: bool

    @traced
    def plan(self) -> Plan:
        """What applying this would do, without saving anything"""

        if self.admin_lock and not self.user.has_perm("enrichment.set_admin_locked"):
            raise ValueError("User cannot set the admin lock")

        grid = GridGenerator(self.user, self.slots, self.students)
        edit_past_lockout = self.user.has_perm("enrichment.edit_past_lockout")

        def get_outcome(row: GridRowSlot) -> Outcome:
            available_ids = row.preferred_option_ids + row.remaining_option_ids
            if self.option.pk not in available_ids:
                return Outcome.UNAVAILABLE

            current = row.valid_selection
            same_option = current and current.current_option.id == self.option.pk
            if current and same_option:
                if current.admin_locked or not self.admin_lock:
                    return Outcome.UNCHANGED

            if not row.editable:
                if row.slot.editable_until < timezone.now() and not edit_past_lockout:
                    return Outcome.CLOSED

                return Outcome.LOCKED

            if same_option:
                return Outcome.LOCK

            # Bulk assignment never overrides a lock, even if the user could
            if current and current.admin_locked:
                return Outcome.LOCKED

            if current and not self.replace:
                return Outcome.KEPT

            # An unavailable option is replaced regardless, as those students
            # are considered unassigned
            if row.currently_selected:
                return Outcome.REPLACE

            return Outcome.ADD

        return Plan(
            [
                Item(
                    slot=row.slot,
                    student=row.student,
                    outcome=get_outcome(row),
                    previous=row.currently_selected,
                )
                for pivoted in grid.pivoted_rows
                for row in pivoted.students
            ]
        )

    @transaction.atomic
    @traced
    def apply(self, plan: Plan) -> None:
        for item in plan.changes:
            # Saved one at a time so that each change is recorded in the history
            signup = Signup.objects.filter(
                slot_id=item.slot.id, student_id=item.student.id
            ).first() or Signup(slot_id=item.slot.id, student_id=item.student.id)

            signup.option = self.option
            signup.admin_locked = self.admin_lock
            signup.save()


def slots_between(start: date, end: date, weekdays: set[int]) -> list[Slot]:
    slots = Slot.objects.filter(date__gte=start, date__lte=end).order_by("date", "pk")

    return [slot for slot in slots if slot.date.weekday() in weekdays]
