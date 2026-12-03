from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import SpooledTemporaryFile

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

INDIA_TZ = timezone(timedelta(hours=5, minutes=30))
HEADER_ROW = 7
EXCEL_MAX_ROW = 1_048_576
GREEN = "244E40"
WHITE = "FFFFFF"
PALE = "EFF5F0"
MONEY = '#,##0.00;[Red](#,##0.00);0.00'


@dataclass(frozen=True)
class Column:
    label: str
    width: int


class RowLimitExceeded(Exception):
    pass


class ReportSheet:
    def __init__(self, sheet, title, generated, filters, columns):
        self.sheet = sheet
        self.count = 0
        self.columns = [Column("No.", 9), *columns]
        self.last_column = get_column_letter(len(self.columns))
        sheet.freeze_panes = "B8"
        sheet.sheet_view.showGridLines = False
        sheet.sheet_format.defaultRowHeight = 17
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.print_title_rows = "1:7"
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        for idx, column in enumerate(self.columns, start=1):
            sheet.column_dimensions[get_column_letter(idx)].width = column.width
        for row in (1, 2, 3, 4, 5, 6):
            sheet.merged_cells.add(f"A{row}:{self.last_column}{row}")
        sheet.row_dimensions[1].height = 29
        sheet.row_dimensions[2].height = 24
        sheet.row_dimensions[4].height = 27
        sheet.row_dimensions[5].height = 27
        sheet.row_dimensions[HEADER_ROW].height = 28
        self.heading("P & P Associates", color=WHITE, fill=GREEN, size=17)
        self.heading(title, color=GREEN, size=14)
        self.heading("Generated " + generated.strftime("%d %b %Y, %I:%M %p") + " IST", color="44594D")
        self.heading(filters[0], color="44594D")
        self.heading(filters[1], color="44594D")
        self.heading(filters[2], color="44594D")
        cells = []
        for column in self.columns:
            cell = WriteOnlyCell(sheet, value=column.label)
            cell.font = Font(bold=True, color=WHITE)
            cell.fill = PatternFill("solid", fgColor=GREEN)
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            cells.append(cell)
        sheet.append(cells)

    def heading(self, value, *, color, fill=None, size=11):
        cell = WriteOnlyCell(self.sheet, value=value)
        cell.data_type = "s"
        cell.font = Font(bold=size > 11, size=size, color=color)
        cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
        if fill:
            cell.fill = PatternFill("solid", fgColor=fill)
        self.sheet.append([cell])

    def row(self, *values):
        if self.count >= EXCEL_MAX_ROW - HEADER_ROW - 2:
            raise RowLimitExceeded("The report exceeds Excel's row limit. Choose a smaller date range.")
        self.count += 1
        self.append((self.count, *values), fill=PALE if self.count % 2 == 0 else None)

    def append(self, values, *, fill=None, bold=False):
        cells = []
        for value in values:
            if isinstance(value, datetime):
                if value.tzinfo:
                    value = value.astimezone(INDIA_TZ).replace(tzinfo=None)
                format_ = "dd mmm yyyy hh:mm"
            elif isinstance(value, date):
                format_ = "dd mmm yyyy"
            elif isinstance(value, Decimal):
                format_ = MONEY
            else:
                format_ = None
            cell = WriteOnlyCell(self.sheet, value=value)
            if isinstance(value, str):
                cell.data_type = "s"
            if format_:
                cell.number_format = format_
            if fill:
                cell.fill = PatternFill("solid", fgColor=fill)
            if bold:
                cell.font = Font(bold=True, color=GREEN)
            cells.append(cell)
        self.sheet.append(cells)

    def finish(self, totals=None):
        if not self.count:
            self.append((None, "No records matched the selected filters."))
        self.sheet.auto_filter.ref = f"A{HEADER_ROW}:{self.last_column}{HEADER_ROW + self.count}"
        if totals is not None:
            self.append((None, *totals), fill=PALE, bold=True)


class ReportWorkbook:
    def __init__(self, title, filters):
        self.book = Workbook(write_only=True)
        self.title = title
        self.generated = datetime.now(INDIA_TZ)
        self.filters = filters

    def sheet(self, title, specs):
        return ReportSheet(self.book.create_sheet(title), self.title + " | " + title,
                           self.generated, self.filters, [Column(*spec) for spec in specs])

    def save(self):
        output = SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b")
        try:
            self.book.save(output)
            size = output.tell()
            output.seek(0)
            return output, size
        except Exception:
            output.close()
            raise

    def close(self):
        for sheet in self.book.worksheets:
            if not sheet.closed:
                sheet.close()
            writer = getattr(sheet, "_writer", None)
            if writer and writer.out:
                if Path(writer.out).exists():
                    writer.cleanup()


def xlsx_chunks(file):
    with file:
        while data := file.read(64 * 1024):
            yield data
