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

Open the page and pick a person - `Thad`, `Noah` or `Tim`. The choice is kept in
this browser (cookie + localStorage), so there's no sign-in. Use the **Switch**
link in the header to change person. Each person's entries and totals are kept
separate, in their own `.md` file.

| Command | Does |
|---|---|
| `timr -u Thad start JOB [description...] [--at WHEN]` | start a timer |
| `timr -u Thad stop [--at WHEN]` | stop that person's running timer |
| `timr -u Thad status` | running timer, elapsed time and totals |
| `timr -u Thad list [--job CODE] [--status ...]` | entries, totals by day and job |
| `timr -u Thad bill Thad.md:3` / `eat ...` | mark an entry billed / ate |
| `timr -u Thad pending Thad.md:3` | clear an entry's status |
| `timr -u Thad edit Thad.md:3 [--job ... --end ...]` | fix an entry |
| `timr -u Thad add JOB "desc" --start WHEN --end WHEN` | add a completed entry by hand |
| `timr people` | list people found in the data root |
| `timr index` / `timr lint` | rebuild and check all files |
| `timr server [--port 8716]` | run the web UI |

`-u/--user` works before or after the command. If `timr.yaml` sets `user:` and
there's only one person's file, you can leave it out; otherwise it's required.
An entry reference can be `Thad.md:3`, or just `3` when `-u Thad` is in effect.

`--at` and manual entry times accept ISO (`2026-12-02 09:00`) or words
(`yesterday 9am`, `now`). Bare times keep the entry's day.

## File format

One line per entry in each person's file:

```
@2026-12-02 09:00-11:30 THF/SSACT - reviewed the subactor lease #billed
@2026-12-02 13:00- THF/SSACT - follow-up call
```

- `HH:MM-` with no end means that person's timer is still running.
- Job codes are plain slash-delimited text; nested codes roll up, so
  `THF/SSACT` also counts toward `THF`.
- `#billed` and `#ate` are exclusive; no tag means pending. `ate` means the work
  was done but the cost was absorbed, not billed to a client.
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
```

## Develop

```
pip install -e ".[dev]"
pytest
```

See `docs/SPEC.md` for the decisions behind the format.
