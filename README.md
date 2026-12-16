# timr

Simple time tracking for a small shop: hours, mileage, billable items, clients
and invoices. The canonical data lives in `data/timr.sqlite` (SQLite). Settings
live in `timr.yaml`. Receipts are files. Backups are zip archives containing the
database, config and receipts.

## Use

```
pip install -e D:/HE/timr
cd D:/HE/timr/data
timr server                     # http://127.0.0.1:8716
```

Open the page and pick a person — Thad, Noah or Tim. The choice is kept in this
browser (cookie + localStorage), so there's no sign-in. Hours are scoped to the
selected person; mileage, items, clients and bills are shared.

The main page shows active timers, the add tabs (**Hours**, **Mileage**,
**Items**) and the activity heatmap. You can run several hours timers and
mileage trips at once; each gets an **Active** card with its own Stop button.
Entering a start time on the Hours tab starts a timer then; the Stop card takes
the stop time. The unified **Records** page holds the sortable, filterable
hours/items/mileage table — the old Hours and Items pages redirect there.

| Command | Does |
|---|---|
| `timr -u Thad start JOB [description...] [--at WHEN]` | start an hours timer |
| `timr -u Thad stop [e3]` | stop a timer (default: most recent open) |
| `timr -u Thad hours [--job ...] [--status ...]` | list hours and totals (`list` also works) |
| `timr -u Thad status` | open timers and totals |
| `timr -u Thad bill e3` / `eat ...` | mark an hour billed / ate |
| `timr -u Thad pending e3` | clear a status |
| `timr -u Thad edit e3 [--job ... --start ... --end ...]` | fix an hour |
| `timr -u Thad add JOB "desc" --start WHEN --end WHEN` | add a completed hour |
| `timr people` | list people |
| `timr index` | summarize |
| `timr export [file.zip]` / `timr import file.zip [--skip-existing]` | backup / restore |
| `timr server [--port 8716]` | run the web UI |

References are `e12` (hour), `i4` (item), `m5` (mileage trip). Times accept
`YYYY-MM-DD HH:MM`, `YYYYMONDD HH:MM`, `yesterday 9am` and `now`.

## Data root

```
data/
  timr.sqlite           canonical database (settings are in timr.yaml)
  timr.yaml             timezone, rounding, default person, invoice numbering,
                        business details, job color rules
  items/                receipt files
  .timr/                old derived index, ignored; safe to delete
```

Older versions stored entries in Markdown files. `python ../scripts/migrate_to_sqlite.py`
imports those files into `timr.sqlite` once (`--force` replaces existing data).
The legacy Markdown files are left in place as a readable backup; they are no
longer read or written by the app.

## Billing

- Clients live in the database (edit on the **Clients** page): name, address,
  contact, payment terms, hourly rate, per-job rate overrides, markup and
  per-mile rate with year overrides.
- Hours, items and mileage trips are selectable with checkboxes; **Bill
  selected** makes a draft invoice. Bills may mix people and jobs for one
  client. Hourly lines are grouped by job code; items and mileage become their
  own lines. A line's **Show** checkbox controls whether it appears on the PDF.
- **Send** freezes a bill and marks its hours/items/trips billed. **Void**
  releases them. Partial payments are recorded on the bill; the balance is
  what remains.
- Fixed bids: **+ Fixed bid** creates a draft with one price line, attaches
  pending hours on the project code at `$0/hr` (hidden on the PDF) and records
  a deposit as a payment.
- PDFs are generated on demand with ReportLab. Numbers come from
  `invoice_format` (default `INV-{seq:04d}`) and `invoice_start`.

## Backup

`timr export` writes a zip with `timr.sqlite`, `timr.yaml` and receipts. `timr
import` restores it. Hidden files, the old `.timr/` index and the archive
itself are excluded. The web UI's **Settings → Backup → Import** closes and
reopens the database around the restore, so the running service sees the new
data immediately. If you use CLI `timr import` against a live data root, stop
the service first.

## Develop

```
pip install -e ".[dev]"
pytest
```

See `docs/SPEC.md` for design decisions.
