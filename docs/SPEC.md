# timr - specification

## 1. Principles

- **Files are the truth.** Each person has one `.md` file in the data root
  holding their hours as plain lines. SQLite in `<root>/.timr/` is derived,
  disposable and rebuilt from file mtimes. If they disagree, the file wins.
- **`cd` is the interface.** `cd D:/HE/timr/data && timr server`, like grazr.
- **KISS.** One line format, no job entities, no auth. Libraries only for
  parsing dates and YAML.
- **Warn, don't refuse.** A malformed `@` line becomes a lint warning; the rest
  of every file is still indexed.
- **Selection, not accounts.** The web UI asks who's working and remembers the
  answer in a cookie + localStorage. No login, roles or shared view: you always
  see one person's data at a time.

## 2. Location

| What | Where |
|---|---|
| Code | `D:/HE/timr` |
| Install | `pip install -e D:/HE/timr` |
| Data root | `D:/HE/timr/data`, ignored by the repo's `.gitignore` |
| Config | `data/timr.yaml` |
| Entries | `data/Thad.md`, `data/Noah.md`, `data/Tim.md` - one per person |
| Index | `data/.timr/index.sqlite` (ignored) |
| Web UI | `http://127.0.0.1:8716` |

A person is any `.md` file directly in the data root; its stem is their name.

## 3. Line format

```
@2026-12-02 09:00-11:30 THF/SSACT - reviewed the lease #billed
```

- `@` + day in `YYYYMONDD` + start time + optional `-end` + job code +
  description. `YYYY-MM-DD` is accepted when parsing and rewritten to
  `YYYYMONDD` on the next save. Display uses `YYYYMONDD` everywhere.
- A trailing `-` (no end) means the timer is still running. Only one open hour
  per person may exist.
- An end time earlier than the start is treated as the next day.
- Job codes are non-empty tokens with no spaces; `/` nests codes. Totals credit
  every parent (`THF/SSACT` → `THF`).
- Status tags `#billed` and `#ate` are exclusive. Neither means pending. Both
  is a warning, read as billed. A sent bill adds `[bill: INV-...]` to each hour
  line and `bill:` to each item file; voiding removes both.
- Non-`@` lines are ignored. Entry refs are `<Person>.md:<line>`.

## 4. Layers

| Module | Role |
|---|---|
| `paths.py` | data root, person files, `.timr/`, atomic writes |
| `config.py` | `timr.yaml`, rounding and default CLI user |
| `model.py` | `Entry`, `Warning`, duration formatting |
| `parse.py` | line parser, time input, canonical writer |
| `index.py` | derived SQLite tables for hours, items, bills, warnings, files |
| `writes.py` | start / stop / mark / edit / add, one atomic line rewrite each |
| `api.py` | `Timer` façade, scoped to one person via `for_user()` |
| `cli.py` | argparse commands, `-u/--user` selection |
| `server.py` | stdlib HTTP server, cookie-based person selection, Jinja2 templates, watch thread |
| `billing.py` | client/item/bill helpers: rates, prefixes, totals, numbering |
| `writes_billing.py` | atomic writes for clients, items and bills |
| `pdf.py` | ReportLab invoice rendering |
| `backup.py` | safe zip export/import of the source files |
| `scripts/import_hours.py` | one-time import of HE-HOURS.xlsx |

## 5. Decisions

- Entries are log lines in one file per person: readable, appendable, and each
  person's data stays separate without a database or a folder per person.
- The running timer is an open log line, not a state file: no hidden state.
- Job codes are plain strings; nesting is just `/`, so no resolver is needed.
- Status is one exclusive hashtag rather than two booleans.
- `bill`, `eat` and `edit` require an explicit `<Person>.md:N` reference.
- Rounding is configured, default exact; stored timestamps never change.
- Job colors come from regex rules in `timr.yaml`, matched against the job code
  only. They are display-only: the files and the index are untouched. The
  **Settings** page edits all of `timr.yaml` (including these rules) with a
  round-trip YAML write, preserving comments and unknown keys.
- The UI and invoice accent is dark walnut `#3d2e17`; the Hughes logo keeps its
  own colors.
- Entries can be sorted by any column (server-side, bookmarkable) and filtered
  by text, job and status; bulk marking applies to explicitly checked rows.
- Port 8716: 8713/8714/8715 already belong to slimpdm, grazr, and cuttr/mapt.
- Browser selection uses a cookie so the server knows the person on every
  request, with localStorage keeping the choice across cookie clears.

## 6. Billing

- `clients/<Name>.md`, `items/<stem>.md` and `bills/INV-YYYY-NNN.md` are plain
  Markdown files with YAML frontmatter; SQLite tables are derived from them.
- A client's `prefixes` map job codes to clients (longest match wins);
  `rate`/`rates` set hourly rates, `markup` the default expense markup.
- Mileage trips are files in `mileage/` (vehicle, start/end miles and times,
  client, description, rate override). Their rate comes from the client's
  `mileage_rate` or its year-keyed `mileage_rates`, falling back to the trip's
  own rate. Trips behave like items for status and billing.
- Items have date, description, vendor, client, job, amount, optional markup,
  status (pending/billed/ate) and an optional receipt file next to the item.
- Bills are one client each but may mix people. Selecting hours/items creates
  a draft; hourly lines are grouped by job code, item lines carry amount and
  markup. Sending freezes client/sender snapshots and marks sources billed.
  Voiding releases them. Payments are recorded against the bill; full payment
  sets status `paid`.
- Invoice numbers come from `invoice_format` in `timr.yaml` (default
  `INV-{seq:04d}`), support `{year}`, `{short_year}` and `{seq}`, and share one
  sequence across all bills starting at `invoice_start`. The next number is
  derived from existing bill filenames.
- PDFs are generated on demand with ReportLab from the bill file; generated
  files are not treated as data.
- A fixed bid is a normal draft bill with a `project` job code, one item line
  for the agreed price, pending hours on that code attached at `$0/hr` with
  `show: false`, and an optional deposit recorded as a payment. No separate
  project entity.
- Lines with `show: false` stay in the bill and count as billed but are omitted
  from the PDF and from invoice totals.
- Payment terms default to `net30`; per-client and per-bill overrides are
  allowed. No sales tax in this version.

## 7. Backup and home server

- `backup.py` exports all source files (people's `.md`, `timr.yaml`,
  `clients/`, `items/`, `bills/`, receipts) to one `.zip` with a small JSON
  manifest. `.timr/`, hidden files and the archive itself are excluded: the
  index is derived and can always be rebuilt.
- Import merges into the data root, overwriting same-named files unless asked
  to skip them. Each entry is checked for traversal, absolute/hidden paths,
  symlinks, unsupported types and size before writing, atomically. Bad entries
  are reported and skipped, in keeping with "warn, don't refuse".
- Both operations are available as `timr export` / `timr import` and under the
  **Backup** page of the web UI. Zip imports get a larger upload cap (100 MB).
- The server still has no authentication. It binds to loopback by default and
  warns when bound elsewhere; a home-server deployment belongs behind a VPN or
  an authenticated reverse proxy.

## 8. HE-HOURS.xlsx import

Each sheet became one person's file. Rows with a job code were imported:
`THF-SSACT` → `THF/SSACT`; rows with In/Out use those times; hours-only rows
start at 08:00; column G became the description; everything is pending. Ten
anomalous Thad rows (nine with 0.0 hours, one with -11.5 hours and no Out) were
skipped. Thad's G8:L13 summary table is not per-hour data and was ignored.
