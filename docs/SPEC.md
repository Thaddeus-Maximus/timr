# timr - specification

## 1. Principles

- **The database is the truth.** Hours, mileage, items, clients and bills live
  in `data/timr.sqlite`. `timr.yaml` holds settings; receipts are files.
  Backups contain the DB, config and receipts.
- **`cd` is the interface.** `cd D:/HE/timr/data && timr server`.
- **KISS.** No auth, no frameworks beyond the stdlib + Jinja2 + ReportLab.
- **Selection, not accounts.** The browser remembers who is selected in a
  cookie + localStorage. Hours are scoped to that person; other records are
  shared.
- **Markdown files are legacy.** The old `.md` store is imported once by
  `scripts/migrate_to_sqlite.py` and kept as a readable backup. It is not read
  or written by the app.

## 2. Locations

| What | Where |
|---|---|
| Code | `D:/HE/timr` |
| Data root | `D:/HE/timr/data`, gitignored |
| Database | `data/timr.sqlite` |
| Config | `data/timr.yaml` |
| Receipts | `data/items/` |
| Web UI | `http://127.0.0.1:8716` |

## 3. Data model

- **people**: ids only; hours belong to a person.
- **entries**: hours with job, description, start/end, status and bill link.
  `end IS NULL` means a running timer; any number can be open at once.
- **mileage**: trips with vehicle, start/end odometer, start/end times, client,
  description, rate and status. `end_miles IS NULL` means a running trip.
- **items**: dated purchases with vendor, client, job, amount, markup, receipt
  and status.
- **clients**: name, address, contact, terms, hourly rate, per-job `rates`,
  markup, `mileage_rate` and year-keyed `mileage_rates`.
- **bills**: draft/sent/paid/void, frozen client/sender snapshots, lines and
  payments. Bill links point at entry/item/trip IDs.

## 4. Billing

- Select pending hours, items and trips with checkboxes, then **Bill selected**.
  One client per bill; hours may come from several people.
- Hourly lines group by job code. Items and mileage become their own lines.
  Rates: client default, per-job override, per-trip override, or `$0` fixed-bid
  hours. A line's `show` flag hides it from the PDF and invoice total.
- Sending marks sources billed; voiding releases them. Payments reduce the
  balance. Invoice numbers come from `invoice_format` / `invoice_start`.

## 5. UI

- Main page: active timer cards, tabs for Hours / Mileage / Items and the
  GitHub-style activity heatmap (52 weeks, job-color blend, darkest at 12h/day).
- **Records** page: one unified table for hours, items and mileage with
  client-side sort, immediate filters, checkbox selection and row click to edit.
  `/entries`, `/hours` and `/items` redirect there.
- Settings page edits all of `timr.yaml` including job color rules, and hosts
  backup export/import.

## 6. Backup

`timr export` zips `timr.sqlite`, `timr.yaml` and receipts; `timr import`
restores. Stop the deployed service before importing a database over a live
one.
