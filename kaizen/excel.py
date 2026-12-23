"""
excel.py - Builds the Excel downloads with openpyxl.

REGISTER_COLUMNS controls the register download. It copies AFPL's own
"Kaizen monitoring" sheet (columns A-T, logo + company name in rows 1-2,
grey headings in row 3). To change the order, move lines in that list.
"""
import io
import os
from datetime import date, datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, NamedStyle, PatternFill, Side
from openpyxl.utils import get_column_letter

from .helpers import fy_label, month_label, month_short, parse_date

HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
HEADER_FONT = Font(bold=True, color="FFFFFF")
TOTAL_FILL = PatternFill("solid", fgColor="DDEBF7")
THIN = Side(style="thin", color="999999")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(wrap_text=True, vertical="top")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _d(value):
    d = parse_date(value) if value else None
    return d if d else None


def _implementers(r):
    return r["implemented_by"] + (f", {r['team_members']}" if r["team_members"] else "")


# ---------------------------------------------------------------------------
# Register download = AFPL "Kaizen monitoring" sheet, column for column (A-T).
# (Header text, width, alignment, function that returns the cell value)
# alignment: left = wrapped text, center, money = #,##0 right, date = DD-MM-YYYY, month = "April 2025"
# Column K (implementation date) is hidden, as in the original sheet; unhide it in Excel to see it.
# ---------------------------------------------------------------------------
def _month_date(r):
    mk = r["month_key"] or ""
    try:
        return date(int(mk[:4]), int(mk[5:7]), 1)
    except ValueError:
        return None


def _mp_date(r):
    d = _d(r["mp_date"])
    return d if d else "No"           # the original sheet writes "No" when there is no MP date


def _money(v):
    return v if v not in (None, "") else None


REGISTER_COLUMNS = [
    ("Sr. No.", 6, "center", lambda i, r: i),
    ("Cell Name", 12, "center", lambda i, r: r["cell_name"]),
    ("Part Name/ Machine Name", 12, "left", lambda i, r: r["part_machine"]),
    ("P/Q/C/ D/S/M", 7, "center", lambda i, r: r["pqcdsm"]),
    ("Pillar Name", 9, "center", lambda i, r: r["pillar_name"]),
    ("Kaizen Theme", 12, "left", lambda i, r: r["theme_display"]),
    ("Kaizen Idea", 16, "left", lambda i, r: r["idea"]),
    ("Before Status (Prod/Hr, Set up time, Tool Change Time, PPM, Cost)", 23, "left", lambda i, r: r["before_text"]),
    ("After Status (Prod/Hr, Set up time, Tool Change Time, PPM, Cost)", 23, "left", lambda i, r: r["after_text"]),
    ("Benefit", 33, "left", lambda i, r: r["benefit"]),
    ("Kaizen Implementation date", 12, "date", lambda i, r: _d(r["impl_date"])),
    ("Month", 13, "month", lambda i, r: _month_date(r)),
    ("Implemented By", 13, "left", lambda i, r: _implementers(r)),
    ("HD Applicability (Other cell/part/machine/plant) Nos.", 13, "center", lambda i, r: r["hd_applicable"]),
    ("HD Implementation status in Nos", 8, "center", lambda i, r: r["hd_implemented"]),
    ("MP worthy Yes/No", 9, "center", lambda i, r: r["mp_worthy"]),
    ("MP Date", 9, "date", lambda i, r: _mp_date(r)),
    ("MP forwarded to DM Yes/No", 11, "center", lambda i, r: r["mp_forwarded"]),
    ("Cost incurred for the kaizen (Rs.)", 11, "money", lambda i, r: _money(r["cost_incurred"])),
    ("Cost saved/year by the kaizen (Rs.)", 11, "money", lambda i, r: _money(r["cost_saved"])),
]
HIDDEN_HEADERS = {"Kaizen Implementation date"}

# Portal-only details (not in the original sheet) go on a second sheet, matched by Sr. No.
DETAIL_COLUMNS = [
    ("Sr. No.", 7, "center", lambda i, r: i),
    ("Kaizen No.", 16, "center", lambda i, r: r["kaizen_no"]),
    ("Old Sr./Kaizen No. (imported)", 13, "center", lambda i, r: r["legacy_no"]),
    ("Status", 11, "center", lambda i, r: r["status"]),
    ("Kaizen Implementation date", 13, "date", lambda i, r: _d(r["impl_date"])),
    ("Coordinator Remarks", 30, "left", lambda i, r: r["remarks"]),
    ("Before Prod/Hr", 10, "center", lambda i, r: r["before_prod_hr"]),
    ("After Prod/Hr", 10, "center", lambda i, r: r["after_prod_hr"]),
    ("Before Set-up (min)", 10, "center", lambda i, r: r["before_setup_min"]),
    ("After Set-up (min)", 10, "center", lambda i, r: r["after_setup_min"]),
    ("Before Tool change (min)", 11, "center", lambda i, r: r["before_toolchange_min"]),
    ("After Tool change (min)", 11, "center", lambda i, r: r["after_toolchange_min"]),
    ("Before PPM", 10, "center", lambda i, r: r["before_ppm"]),
    ("After PPM", 10, "center", lambda i, r: r["after_ppm"]),
    ("Before Cost (Rs.)", 11, "money", lambda i, r: _money(r["before_cost"])),
    ("After Cost (Rs.)", 11, "money", lambda i, r: _money(r["after_cost"])),
]

LOGO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "img", "aakar-emblem.png")
SHEET_FONT = "Calibri"
GREY_FILL = PatternFill("solid", fgColor="D9D9D9")
BLACK = Side(style="thin", color="000000")
GRID = Border(left=BLACK, right=BLACK, top=BLACK, bottom=BLACK)
DATA_ROW_MIN_PT = 60                  # rows in the original sheet are about 60 pt high
LINE_PT = 11                          # one line of 8 pt text


def _title(ws, title, subtitle, ncols):
    """Rows 1-2: company header and report description. Data headers go on row 3."""
    ws.cell(row=1, column=1, value=title).font = Font(bold=True, size=14, color="1F4E78")
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(ncols, 1))
    ws.cell(row=2, column=1, value=subtitle).font = Font(italic=True, size=9, color="555555")
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max(ncols, 1))


def _header_row(ws, row, headers):
    for col, text in enumerate(headers, start=1):
        c = ws.cell(row=row, column=col, value=text)
        c.fill, c.font, c.alignment, c.border = HEADER_FILL, HEADER_FONT, CENTER, BORDER
    ws.row_dimensions[row].height = 32


def _text_safe(cell):
    """
    Text typed by users that starts with '=' must stay text, not become an Excel
    formula (e.g. '=> time reduced' or a malicious =HYPERLINK(...)).
    """
    if isinstance(cell.value, str) and cell.value[:1] == "=":
        cell.data_type = "s"
    return cell


def _save(wb):
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _register_styles(wb):
    """Named styles, registered once and shared by every cell (fast for 5,000+ rows)."""
    font = Font(name=SHEET_FONT, size=8)
    spec = {
        "left": ("General", Alignment(horizontal="left", vertical="center", wrap_text=True)),
        "center": ("General", Alignment(horizontal="center", vertical="center", wrap_text=True)),
        "money": ("#,##0", Alignment(horizontal="right", vertical="center")),
        "date": ("DD-MM-YYYY", Alignment(horizontal="center", vertical="center", wrap_text=True)),
        "month": ("mmmm yyyy", Alignment(horizontal="right", vertical="center")),
    }
    names = {}
    for key, (fmt, align) in spec.items():
        name = f"kzr_{key}"
        if name not in wb.named_styles:
            wb.add_named_style(NamedStyle(name=name, font=font, border=GRID, alignment=align, number_format=fmt))
        names[key] = name
    return names


def _row_height(values, columns):
    """Rough height so wrapped text is not cut off (Excel does not resize rows written by a program)."""
    lines = 1
    for v, (_h, width, kind, _f) in zip(values, columns):
        if kind not in ("left", "center") or not isinstance(v, str) or not v:
            continue
        per_line = max(int(width * 1.3), 1)
        n = sum(max(1, -(-len(part) // per_line)) for part in v.splitlines() or [""])
        lines = max(lines, n)
    return min(max(DATA_ROW_MIN_PT, lines * LINE_PT + 8), 409)


def _sheet_heading(ws, company, title, ncols, logo=True):
    """Rows 1-2 as in the original sheet: logo at A1:B2, company name and title centred over C:last."""
    last = get_column_letter(ncols)
    ws.merge_cells("A1:B2")
    ws.merge_cells(f"C1:{last}1")
    ws.merge_cells(f"C2:{last}2")
    big = Font(name=SHEET_FONT, size=18, bold=True)
    for row, text in ((1, company), (2, title)):
        c = ws.cell(row=row, column=3, value=text)
        c.font, c.alignment = big, Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[row].height = 26
    for row in (1, 2):
        for col in range(1, ncols + 1):
            ws.cell(row=row, column=col).border = GRID
    if logo and os.path.exists(LOGO):
        try:
            from openpyxl.drawing.image import Image as XLImage
            img = XLImage(LOGO)
            img.height, img.width = 54, round(54 * img.width / img.height)
            ws.add_image(img, "A1")
        except Exception:  # noqa: BLE001 - no Pillow or unreadable image: sheet is still fine without it
            pass


def _sheet_headers(ws, columns, row=3, height=80):
    font = Font(name=SHEET_FONT, size=10, bold=True)
    align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for col, (text, width, _k, _f) in enumerate(columns, start=1):
        c = ws.cell(row=row, column=col, value=text)
        c.font, c.fill, c.alignment, c.border = font, GREY_FILL, align, GRID
        ws.column_dimensions[get_column_letter(col)].width = width
    ws.row_dimensions[row].height = height


def _sheet_rows(ws, rows, columns, styles, first_row=4):
    for idx, r in enumerate(rows, start=1):
        values = [fn(idx, r) for _h, _w, _k, fn in columns]
        rn = first_row + idx - 1
        for col, (v, (_h, _w, kind, _f)) in enumerate(zip(values, columns), start=1):
            c = _text_safe(ws.cell(row=rn, column=col, value=v))
            c.style = styles[kind if not (kind in ("date", "money", "month") and isinstance(v, str)) else "center"]
        ws.row_dimensions[rn].height = _row_height(values, columns)


def _print_setup(ws, ncols, nrows, paper=8):
    """Landscape, all columns on one page width, headings repeated on every page. paper 8 = A3, 9 = A4."""
    last = get_column_letter(ncols)
    ws.freeze_panes = "C4"
    ws.auto_filter.ref = f"A3:{last}{max(nrows, 1) + 3}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = paper
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "1:3"
    ws.print_area = f"A1:{last}{max(nrows, 1) + 3}"
    ws.page_margins.left = ws.page_margins.right = 0.3
    ws.page_margins.top = ws.page_margins.bottom = 0.5
    ws.sheet_view.zoomScale = 90


def register_workbook(rows, company, description, user_name, show_date=False):
    """
    Kaizen register in AFPL's own "Kaizen monitoring" layout (columns A-T, headings on row 3).
    Sheet 2 "Portal details" has the portal-only fields for the same Sr. No.
    show_date=True keeps column K (implementation date) visible, e.g. in the blank import template.
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Kaizen all department"
    styles = _register_styles(wb)
    n = len(REGISTER_COLUMNS)
    _sheet_heading(ws, company, "Kaizen monitoring", n)
    _sheet_headers(ws, REGISTER_COLUMNS)
    _sheet_rows(ws, rows, REGISTER_COLUMNS, styles)
    if not show_date:
        for col, (h, _w, _k, _f) in enumerate(REGISTER_COLUMNS, start=1):
            if h in HIDDEN_HEADERS:
                ws.column_dimensions[get_column_letter(col)].hidden = True
    _print_setup(ws, n, len(rows))

    stamp = f"{description} | Exported by {user_name} on {datetime.now():%d-%m-%Y %H:%M} | {len(rows)} kaizens"
    wd = wb.create_sheet("Portal details")
    _sheet_heading(wd, company, "Kaizen monitoring – portal details", len(DETAIL_COLUMNS))
    _sheet_headers(wd, DETAIL_COLUMNS, height=45)
    _sheet_rows(wd, rows, DETAIL_COLUMNS, styles)
    for rn in range(4, len(rows) + 4):              # these rows hold short values only
        wd.row_dimensions[rn].height = None
    note = wd.cell(row=len(rows) + 5, column=1, value=stamp)
    note.font = Font(name=SHEET_FONT, size=8, italic=True, color="555555")
    _print_setup(wd, len(DETAIL_COLUMNS), len(rows), paper=9)

    wb.properties.title = "Kaizen monitoring"
    wb.properties.creator = f"{company} Kaizen Portal"
    wb.properties.description = stamp
    wb.active = 0
    return _save(wb)


def _matrix_sheet(ws, title, subtitle, first_header, names, months, counts, extra_rows=None):
    """
    A month-wise summary table with Excel formulas for totals:
        names x months, Total column (=SUM), Total row (=SUM).
    counts: {(name, month_key): number}
    extra_rows: list of (label, [values per month] or callable(col_letter, total_row) -> formula)
    """
    ncols = len(months) + 2
    _title(ws, title, subtitle, ncols)
    _header_row(ws, 3, [first_header] + [month_short(m) for m in months] + ["Total"])
    first, last = 4, 4 + len(names) - 1
    for i, name in enumerate(names):
        r = first + i
        _text_safe(ws.cell(row=r, column=1, value=name)).border = BORDER
        for j, m in enumerate(months, start=2):
            c = ws.cell(row=r, column=j, value=counts.get((name, m), 0))
            c.border, c.alignment = BORDER, CENTER
        last_col = get_column_letter(len(months) + 1)
        c = ws.cell(row=r, column=ncols, value=f"=SUM(B{r}:{last_col}{r})")
        c.font, c.border, c.alignment = Font(bold=True), BORDER, CENTER

    total_row = last + 1
    ws.cell(row=total_row, column=1, value="Total").font = Font(bold=True)
    for j in range(2, ncols + 1):
        col = get_column_letter(j)
        formula = f"=SUM({col}{first}:{col}{last})" if names else 0
        c = ws.cell(row=total_row, column=j, value=formula)
        c.font, c.fill, c.border, c.alignment = Font(bold=True), TOTAL_FILL, BORDER, CENTER
    ws.cell(row=total_row, column=1).fill = TOTAL_FILL
    ws.cell(row=total_row, column=1).border = BORDER

    row = total_row
    for label, values, fmt in (extra_rows or []):
        row += 1
        ws.cell(row=row, column=1, value=label).font = Font(bold=True)
        ws.cell(row=row, column=1).border = BORDER
        for j in range(2, ncols + 1):
            col = get_column_letter(j)
            v = values(col, total_row, row) if callable(values) else (
                values[j - 2] if j - 2 < len(values) else None)
            c = ws.cell(row=row, column=j, value=v)
            c.border, c.alignment = BORDER, CENTER
            if fmt:
                c.number_format = fmt

    ws.column_dimensions["A"].width = 26
    for j in range(2, ncols + 1):
        ws.column_dimensions[get_column_letter(j)].width = 9
    ws.freeze_panes = "B4"


def summary_workbook(company, fy, months, dept_names, dept_counts, pillar_names, pillar_counts,
                     hd_by_month, targets, scope_text, user_name):
    """Department-wise and pillar-wise month-wise summary sheets with formulas."""
    wb = Workbook()
    stamp = f"FY {fy_label(fy)} | {scope_text} | Approved kaizens | Exported by {user_name} on {datetime.now():%d-%m-%Y %H:%M}"

    ws = wb.active
    ws.title = "Kaizen summary"
    n_months = len(months)
    total_col = get_column_letter(n_months + 2)

    def hd_values(col, total_row, row):
        if col == total_col:
            return f"=SUM(B{row}:{get_column_letter(n_months + 1)}{row})"
        return hd_by_month.get(months[ord(col) - ord("B")] if len(col) == 1 else "", 0)

    def kz_plus_hd(col, total_row, row):
        return f"={col}{total_row}+{col}{total_row + 1}"

    def target_values(col, total_row, row):
        if col == total_col:
            return f"=SUM(B{row}:{get_column_letter(n_months + 1)}{row})"
        t = targets.get(months[ord(col) - ord("B")])
        return t if t else None

    def pct(col, total_row, row):
        return f'=IF(N({col}{row - 1})>0,{col}{row - 2}/{col}{row - 1},"")'

    extra = [("HD implemented (Nos.)", hd_values, None),
             ("Kaizen + HD", kz_plus_hd, None),
             ("Target", target_values, None),
             ("% Achieved", pct, "0%")]
    _matrix_sheet(ws, f"{company} – Kaizen summary (department-wise)", stamp, "Cell / Department",
                  dept_names, months, dept_counts, extra)

    ws2 = wb.create_sheet("Pillarwise Kaizen status")
    _matrix_sheet(ws2, f"{company} – Pillar-wise Kaizen status", stamp, "Pillar",
                  pillar_names, months, pillar_counts)
    return _save(wb)
