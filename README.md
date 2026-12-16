# timr

Simple time tracking in plain Markdown files: one file per person, a derived
SQLite index you can throw away, and a small stdlib web UI. Built with the same
patterns as [grazr](../grazr): `cd` is the interface, files are the truth,
warnings instead of refusals.

## Use

```
pip install -e D:/HE/timr
cd D:/HE/timr/data
timr server                     # http://127.0.0.1:8716
```

Open the page and pick a person — `Thad`, `Noah` or `Tim`. The choice is kept in
this browser (cookie + localStorage), so there's no sign-in. Use the **Switch**
link in the header to change person. Each person's hours and totals are kept
separate, in their own `.md` file.

Leaving **Start at** blank and clicking **Start timer** runs an open timer.
Enter a start time and a **Stop at** field appears with a **Record event**
button, which records the time in one go (back-dated, pending).

On desktop the time fields are plain text (prefilled with the current time for
**Stop at**); you can type `2026-12-09 14:30`, `yesterday 9am` or `now`, or click
**Now**. On small screens they become the native datetime picker. The stop form
also lets you correct the work description before closing the timer.

| Command | Does |
|---|---|
| `timr -u Thad start JOB [description...] [--at WHEN]` | start a timer |
| `timr -u Thad stop [--at WHEN]` | stop that person's running timer |
| `timr -u Thad status` | running timer, elapsed time and totals |
| `timr -u Thad hours [--job CODE] [--status ...]` | hours, totals by day and job (`list` also works) |
| `timr -u Thad bill Thad.md:3` / `eat ...` | mark an hour billed / ate |
| `timr -u Thad pending Thad.md:3` | clear an hour's status |
| `timr -u Thad edit Thad.md:3 [--job ... --end ...]` | fix an hour |
| `timr -u Thad add JOB "desc" --start WHEN --end WHEN` | add a completed hour by hand |
| `timr people` | list people found in the data root |
| `timr index` / `timr lint` | rebuild and check all files |
| `timr export [file.zip]` | zip up all source files (never the index) |
| `timr import file.zip [--skip-existing]` | merge a backup into this data root |
| `timr server [--host 127.0.0.1] [--port 8716]` | run the web UI |

The **Entries** page has clickable column headers to sort, a text search plus
job/status filters, and checkboxes: select rows (or "all") and use **Mark
billed / ate / pending** to change them in one go. Job codes show as colored
chips according to the rules in `timr.yaml`.

`-u/--user` works before or after the command. If `timr.yaml` sets `user:` and
there's only one person's file, you can leave it out; otherwise it's required.
An hour reference can be `Thad.md:3`, or just `3` when `-u Thad` is in effect.

`--at` and manual hour times accept ISO (`2026-12-02 09:00`) or words
(`yesterday 9am`, `now`). Bare times keep the hour's day.

## Home server

The server binds to `127.0.0.1` by default — reachable only from the machine
itself. There is **no sign-in**: the cookie only picks a person, and anyone who
can reach the port can read and change everyone's data. For a home server, keep
it on loopback and put an authenticated layer in front of it (Tailscale/WireGuard,
or a reverse proxy with basic auth), or bind to the LAN only on a network you
trust. Binding to a non-loopback host prints a warning on startup.

Example systemd unit (`/etc/systemd/system/timr.service`):

```ini
[Unit]
Description=timr time tracker
After=network.target

[Service]
Type=simple
User=he
WorkingDirectory=/home/he/timr/data
ExecStart=/home/he/.local/bin/timr server --host 127.0.0.1 --port 8716
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

`sudo systemctl daemon-reload && sudo systemctl enable --now timr`. The web UI
uses a responsive layout and works in a phone browser; adding it to the home
screen gives a standalone-like window. Wide tables scroll sideways on small
screens. With a Caddy reverse proxy, for example:

```
timr.home.example.com {
  basic_auth {
    he $2a$14$...   # caddy hash-password
  }
  reverse_proxy 127.0.0.1:8716
}
```

Receipt uploads are capped at 1 MB each; zip imports at 100 MB. For scheduled
backups, `cd /home/he/timr/data && timr export /backups/timr-$(date +%F).zip`.

## Backup and restore

Use **Backup** in the web UI, or the CLI, to save or restore the data root as a
single `.zip`:

```
timr export /backups/timr-2026-12-03.zip
timr import /backups/timr-2026-12-03.zip
```

The archive contains every person's `.md` file, `timr.yaml`, and the
`clients/`, `items/` and `bills/` folders including receipt files. The derived
`.timr/index.sqlite`, hidden files and the archive itself are excluded. Import
merges files into the current data root and overwrites same-named files by
default; `--skip-existing` (or the web form's **Keep mine**) leaves them alone.
A small `timr-backup.json` manifest records the app, format and date.

Unsafe entries are refused one at a time and reported, without stopping the
rest: paths that escape the data root, absolute paths, hidden or derived
folders, symlinks, executables and files over 32 MB. The index is rebuilt
automatically after an import, and the server also picks up changes every two
seconds.

## File format

One line per hour in each person's file:

```
@2026DEC02 09:00-11:30 THF/SSACT - reviewed the subactor lease #billed
@2026DEC02 13:00- THF/SSACT - follow-up call
```

- Dates are written `YYYYMONDD` (e.g. `2026DEC02`). `2026-12-02` is accepted on
  input and converted when the line is next written.
- `HH:MM-` with no end means that person's timer is still running.
- Job codes are plain slash-delimited text; nested codes roll up, so
  `THF/SSACT` also counts toward `THF`.
- `#billed` and `#ate` are exclusive; no tag means pending. `ate` means the work
  was done but the cost was absorbed, not billed to a client.
- Sending a bill writes `#billed [bill: INV-0001]` onto each hour line and sets
  `status: billed` / `bill: INV-0001` on each item file. Voiding removes them.
- Lines that don't start with `@` are comments/headings and are ignored. Bad
  `@` lines become lint warnings; the rest of the file still loads.

## Data root

```
data/
  timr.yaml      settings (timezone, rounding, default CLI user)
  Thad.md        one file per person, named after them
  Noah.md
  Tim.md
  HE-HOURS.xlsx  the source spreadsheet, kept for reference
  .timr/         disposable index (ignored)
```

## Clients, items and bills

- **Clients** live in `clients/<Name>.md`: name, address, contact, email, phone,
  payment terms, default hourly rate, default markup and job-code prefixes
  (e.g. `THF` matches `THF/SSACT`). Longest prefix wins when more than one client
  matches. Edit them under **Clients** in the web UI.
- **Mileage** trips live in `mileage/<date>-<name>.md` with vehicle, start/end
  odometer readings, start/end times, client and description. Record them from
  the **Mileage** tab on the main page. Rates come from the client's
  `mileage_rate` with optional `mileage_rates: {2026: 0.72}` year overrides; a
  trip can set its own `rate`. Trips are selectable for bills and render as
  mileage lines.
- **Billable items** live in `items/<date>-<name>.md`: date, description, vendor,
  client, job, amount, status and an optional receipt file stored next to the
  item. Add them under **Items**; receipts upload with the item form.
- **Bills** live in `bills/INV-YYYY-NNN.md`: draft/sent/paid/void, issue and due
  dates, frozen snapshots of client and sender info, the hours and items used,
  hourly and item lines, and payments.
- Select pending hours or items with their checkboxes and choose **Bill
  selected** to make a draft. Edit lines on the draft, then **Send bill** to
  freeze it and mark its hours/items billed. Voiding a sent bill releases
  them again. Record partial payments on the bill page; paying in full moves it
  to `paid`.
- **PDFs** are generated on demand from the bill Markdown file
  (`/bills/INV-0001/pdf`) with ReportLab. No generated files are stored.
- **Fixed bids**: use **+ Fixed bid** on the Bills page (or
  `timr fixedbid <client> "Phase 1" --job THF/FIXED-2026 --total 5000 --deposit 1000`).
  This creates a draft bill with the agreed price as one line, attaches pending
  hours on that job code at `$0/hr` (hidden from the PDF but marked billed), and
  records the deposit as a payment. Send it like any other bill; the balance is
  what remains.
- Each bill line has a **Show** checkbox. Turn it off to keep a line out of the
  invoice and its total while still recording it in the bill.
- The **Bills** page shows outstanding totals by client and oldest due date.

Set your business details (name, address, email, phone, tax ID) in `timr.yaml`
under `business:` — they appear on every invoice and are copied into each bill
when it is created.

## Importing HE-HOURS.xlsx

The one-time script `scripts/import_hours.py` created the three files from the
spreadsheet's sheets (Date, CODE, In/Out or Hrs, description in column G).
Rows with a job code were imported; hours-only rows were placed at 08:00,
hyphenated codes became slash codes, and everything is pending. Rows with zero
or negative hours were skipped. To re-run:

```
cd D:/HE/timr/data
python ../scripts/import_hours.py HE-HOURS.xlsx
```

It rewrites each person's file, so don't run it after making edits in timr.

## Config (`timr.yaml`)

```yaml
timezone: America/Chicago
round: none   # none | 6m | 15m | 30m, applied to displayed durations only
user: Thad    # default person for CLI commands

# Invoice numbers: {year}, {short_year} and {seq} are supported.
# Sequence runs across all bills; invoice_start is the first number used.
invoice_format: 'INV-{seq:04d}'
invoice_start: 1

colors:        # first matching regex colors the job chip; display only
  - match: '^THF'
    color: blue
  - match: '^SC$'
    color: red
```

Colors are `blue`, `red`, `green`, `orange`, `purple`, `yellow`, `gray`,
`brown`, or any `#rrggbb` value. All of these settings — including the color
rules and your business details — can be edited on the **Settings** page in the
web UI.

## Develop

```
pip install -e ".[dev]"
pytest
```

See `docs/SPEC.md` for the decisions behind the format.
