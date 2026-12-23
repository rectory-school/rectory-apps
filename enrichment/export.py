"""Spreadsheet exports of enrichment assignments"""

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from enrichment.slots import GridGenerator

HEADINGS = ["Date", "Facilitator", "Location", "Student"]
WIDTHS = [12, 28, 28, 28]


def rosters_workbook(grid: GridGenerator) -> bytes:
    """One row for each student assigned to a facilitator on a date"""

    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Rosters"
    sheet.append(HEADINGS)

    for slot, entries in grid.roster.items():
        for entry in entries:
            for student in entry.students:
                sheet.append(
                    [slot.date, entry.option.teacher.name, entry.location, student.name]
                )
                row = sheet.max_row
                sheet.cell(row, 1).number_format = "yyyy-mm-dd"
                # Otherwise text starting with "=" is taken to be a formula
                for column in range(2, len(HEADINGS) + 1):
                    sheet.cell(row, column).data_type = "s"

    for column, width in enumerate(WIDTHS, start=1):
        sheet.cell(1, column).font = Font(bold=True)
        sheet.column_dimensions[get_column_letter(column)].width = width

    # Keep the headings in view, and let the rows be sorted and filtered
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions

    out = BytesIO()
    workbook.save(out)
    return out.getvalue()
