"""One-time import of data/HE-HOURS.xlsx into one .md file per sheet/person.

    python scripts/import_hours.py [path/to/HE-HOURS.xlsx]

Rows are time entries when column A is a date and column F has a job code.
In/Out (C/D) are used when present; otherwise the hours in E are placed at an
08:00 start. Column G is the description. Thad's summary table in G8:L13 is
not per-entry data, so it is ignored. Everything imports as pending.
"""
from __future__ import annotations

import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from timr.parse import format_line
from timr.paths import atomic_write, data_root


def as_date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return None


def as_time(v) -> time | None:
    if isinstance(v, datetime):
        return v.time().replace(second=0, microsecond=0)
    if isinstance(v, time):
        return v.replace(second=0, microsecond=0)
    return None


def as_hours(v) -> float | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def description(sheet, row: int, code: str, user: str) -> str:
    v = sheet.cell(row, 7).value
    if not v:
        return ""
    text = str(v).strip()
    # Thad's G8:L13 is a by-code summary, not a per-entry description.
    if user == "Thad" and row <= 13:
        return ""
    if text.lower() in ("code", "code 2") or text == code:
        return ""
    return text


def main(argv: list[str] | None = None) -> int:
    argv = list(argv if argv is not None else sys.argv[1:])
    root = data_root()
    xlsx = Path(argv[0]).resolve() if argv else root / "HE-HOURS.xlsx"
    if not xlsx.exists():
        print(f"not found: {xlsx}", file=sys.stderr)
        return 1
    wb = openpyxl.load_workbook(xlsx, data_only=True)
    for sheet in wb.worksheets:
        user = sheet.title.strip()
        lines = [f"# {user} - imported from {xlsx.name}"]
        count = 0
        for row in range(2, sheet.max_row + 1):
            day = as_date(sheet.cell(row, 1).value)
            code = sheet.cell(row, 6).value
            if day is None or code is None or not str(code).strip():
                continue
            code = str(code).strip().replace("-", "/")
            start = as_time(sheet.cell(row, 3).value)
            end = as_time(sheet.cell(row, 4).value)
            if start and not end:
                continue
            if not start:
                hours = as_hours(sheet.cell(row, 5).value)
                if hours is None or hours <= 0:
                    continue
                start = time(8, 0)
                end = (datetime.combine(day, start) + timedelta(minutes=round(hours * 60))).time()
            lines.append(format_line(day, start, end, code,
                                     description(sheet, row, code, user), "pending"))
            count += 1
        path = root / f"{user}.md"
        atomic_write(path, "\n".join(lines) + "\n")
        print(f"{path.name}: {count} entries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
