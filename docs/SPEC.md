# timr - specification

## 1. Principles

- **Files are the truth.** Each person has one `.md` file in the data root
  holding their entries as plain lines. SQLite in `<root>/.timr/` is derived,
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

- `@` + ISO day + start time + optional `-end` + job code + description.
- A trailing `-` (no end) is a running entry. Only one per person may exist.
- An end time earlier than the start is treated as the next day.
- Job codes are non-empty tokens with no spaces; `/` nests codes. Totals credit
  every parent (`THF/SSACT` → `THF`).
- Status tags `#billed` and `#ate` are exclusive. Neither means pending. Both
  is a warning, read as billed.
- Non-`@` lines are ignored. Entry refs are `<Person>.md:<line>`.

## 4. Layers

| Module | Role |
|---|---|
| `paths.py` | data root, person files, `.timr/`, atomic writes |
| `config.py` | `timr.yaml`, rounding and default CLI user |
| `model.py` | `Entry`, `Warning`, duration formatting |
| `parse.py` | line parser, time input, canonical writer |
| `index.py` | derived SQLite tables for entries, warnings, files (per user) |
| `writes.py` | start / stop / mark / edit / add, one atomic line rewrite each |
| `api.py` | `Timer` façade, scoped to one person via `for_user()` |
| `cli.py` | argparse commands, `-u/--user` selection |
| `server.py` | stdlib HTTP server, cookie-based person selection, Jinja2 templates, watch thread |
| `scripts/import_hours.py` | one-time import of HE-HOURS.xlsx |

## 5. Decisions

- Entries are log lines in one file per person: readable, appendable, and each
  person's data stays separate without a database or a folder per person.
- The running timer is an open log line, not a state file: no hidden state.
- Job codes are plain strings; nesting is just `/`, so no resolver is needed.
- Status is one exclusive hashtag rather than two booleans.
- `bill`, `eat` and `edit` require an explicit `<Person>.md:N` reference.
- Rounding is configured, default exact; stored timestamps never change.
- Port 8716: 8713/8714/8715 already belong to slimpdm, grazr, and cuttr/mapt.
- Browser selection uses a cookie so the server knows the person on every
  request, with localStorage keeping the choice across cookie clears.

## 6. HE-HOURS.xlsx import

Each sheet became one person's file. Rows with a job code were imported:
`THF-SSACT` → `THF/SSACT`; rows with In/Out use those times; hours-only rows
start at 08:00; column G became the description; everything is pending. Ten
anomalous Thad rows (nine with 0.0 hours, one with -11.5 hours and no Out) were
skipped. Thad's G8:L13 summary table is not per-entry data and was ignored.
