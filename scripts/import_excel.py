"""
import_excel.py - Import the old Excel register into the portal from the command line.

The same import is available in the portal: Administration > Import Excel
(admin only), with a "check first" step. This script is kept for IT use.
All the clean-up rules are described in kaizen/kaizen_import.py.

An import report (Excel) lists every row that needs checking: unknown employee,
missing date, unknown theme, etc.

USAGE (from the project folder):
  venv\\Scripts\\python scripts\\import_excel.py "Kaizen monitoring sheet 25-26.xlsx" --dry-run
  venv\\Scripts\\python scripts\\import_excel.py "Kaizen monitoring sheet 25-26.xlsx"
Options:
  --dry-run          check only, nothing is saved (report is still created)
  --replace          delete previously imported rows first, then import again
  --add              add only rows not yet in the portal (keeps earlier imports)
  --sheet NAME       sheet name (default "Kaizen all department")
  --header-row N     header row number (default: found automatically, normally 3)
"""
import argparse
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import BASE_DIR, Config  # noqa: E402
from kaizen.db import connect, init_schema  # noqa: E402
from kaizen import kaizen_import as ki  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="Import the old Kaizen Excel register.")
    ap.add_argument("workbook")
    ap.add_argument("--sheet", default=ki.DEFAULT_SHEET)
    ap.add_argument("--header-row", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--replace", action="store_true")
    group.add_argument("--add", action="store_true")
    args = ap.parse_args()
    mode = "replace" if args.replace else "add" if args.add else "refuse"

    if not os.path.exists(args.workbook):
        print("File not found:", args.workbook)
        return 1
    os.makedirs(os.path.dirname(Config.DATABASE), exist_ok=True)
    conn = connect(Config.DATABASE)
    init_schema(conn)
    try:
        try:
            book = ki.read_workbook(args.workbook, args.sheet, args.header_row)
            for msg, params in book["notes"]:
                print(msg.format(**params))
            result = ki.import_rows(conn, book["rows"], book["header_row"], mode=mode)
            result.update(sheet=book["sheet"])
        except ki.ImportError_ as e:
            conn.rollback()
            print("ERROR:", e)
            return 1
        print(f"Sheet: {book['sheet']}  (headings in row {book['header_row']})")
        print("Columns found:")
        for field, head in result["columns"]:
            print(f"  {field:15s} <- {head}")
        if result["unmapped"]:
            print("Columns NOT used:", ", ".join(result["unmapped"]))
        if result["deleted"]:
            print(f"Deleted {result['deleted']} previously imported rows.")
        conn.execute("INSERT INTO audit_log(action, entity, details, ip) VALUES ('import', 'kaizen', ?, 'script')",
                     (f'{{"file": "{os.path.basename(args.workbook)}", "imported": {result["imported"]}, '
                      f'"skipped": {result["skipped"]}, "mode": "{mode}"}}',))
        if args.dry_run:
            conn.rollback()
        else:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    report_path = os.path.join(BASE_DIR, f"import_report_{datetime.now():%Y%m%d_%H%M%S}.xlsx")
    ki.report_workbook(result, args.workbook, saved=not args.dry_run).save(report_path)
    print(f"\n{'DRY RUN - nothing saved. ' if args.dry_run else ''}Imported: {result['imported']}   "
          f"Skipped: {result['skipped']}" + (f"   Already in portal: {result['duplicates']}" if mode == "add" else ""))
    c = result["counts"]
    print(f"Errors: {c['ERROR']}   Warnings: {c['WARNING']}   Info: {c['INFO']}")
    if result["new_cells"]:
        print("New cells added:", ", ".join(result["new_cells"]))
    print("Import report:", report_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
