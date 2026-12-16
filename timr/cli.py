"""`timr <command>`, run from inside the data root (spec §7)."""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from . import __version__, backup, billing, config
from .api import Timer
from .model import duration_text
from .parse import parse_when
from .paths import data_root, users
from .writes import WriteError, add as write_add, edit as write_edit, mark as write_mark, \
    start as write_start, stop as write_stop
from .writes_billing import create_fixed_bid


def _root(args) -> Path:
    return data_root(args.root)


def _user(args) -> str:
    u = getattr(args, "user", None) or ""
    root = _root(args)
    if not u:
        u = config.load(root).get("user", "") or ""
    if not u:
        names = users(root)
        if len(names) == 1:
            return names[0]
        raise WriteError("pick a person with -u (or set `user:` in timr.yaml)")
    return u


def _timer(args, require_user: bool = True) -> Timer:
    return Timer(_root(args), _user(args) if require_user else None)


def _stamp(s: str | None) -> str:
    if not s:
        return "            "
    return datetime.strptime(s, "%Y-%m-%dT%H:%M").strftime("%d %b %H:%M")


def _print_entries(rows: list[dict]) -> None:
    for e in rows:
        end = _stamp(e["end"]) if e["end"] else "          "
        flag = "" if e["status"] == "pending" else f" #{e['status']}"
        print(f"{e['ref']:<16} {_stamp(e['start'])} - {end}  "
              f"{e['duration']:>7}  {e['job']:<20} {flag}  {e['description']}")


def cmd_start(args):
    at = parse_when(args.at) if args.at else None
    if args.at and at is None:
        raise WriteError(f"can't read --at: {args.at!r}")
    ref, _ = write_start(_root(args), _user(args), args.job, " ".join(args.description), at=at)
    print(f"{_user(args)} started {ref}: {args.job}" +
          (" - " + " ".join(args.description) if args.description else ""))
    return 0


def cmd_stop(args):
    at = parse_when(args.at) if args.at else None
    if args.at and at is None:
        raise WriteError(f"can't read --at: {args.at!r}")
    e = write_stop(_root(args), _user(args), at=at, ref=getattr(args, "ref", None))
    print(f"{_user(args)} stopped {e['ref']}: {e['job']} - {e['duration']}")
    return 0


def cmd_list(args):
    t = _timer(args)
    rows = t.entries(job=args.job, status=args.status, limit=args.limit)
    print(f"--- {t.user} ---")
    _print_entries(rows)
    if not rows:
        return 0
    if args.limit:
        shown = sum(r["minutes"] or 0 for r in rows)
        print(f"\n  shown: {len(rows)} hours, "
              f"{duration_text(shown, t.rounding)}")
        return 0
    print()
    days = t.by_day(args.status)
    for d in days:
        print(f"  {d['day']}  {d['duration']:>8}  ({d['count']} entries)")
    print()
    for r in t.totals(args.status):
        print(f"  {r['job']:<24} {r['duration']:>8}  ({r['count']} entries)")
    total = sum(d["minutes"] for d in days)
    print(f"  {'TOTAL':<24} {duration_text(total, t.rounding):>8}")
    return 0


def cmd_status(args):
    t = _timer(args)
    e = t.open_entry()
    if e:
        start = datetime.strptime(e["start"], "%Y-%m-%dT%H:%M")
        elapsed = datetime.now() - start
        h, m = divmod(int(elapsed.total_seconds() // 60), 60)
        print(f"{t.user} running {e['ref']}: {e['job']} - {e['description']} ({h}h {m}m so far)")
    else:
        print(f"no timer running for {t.user}")
    print(t.summary_text())
    return 0


def _cmd_mark(args, status):
    e = write_mark(_root(args), _user(args), args.ref, status)
    print(f"{e['ref']}: {e['job']} → {status}")
    return 0


def cmd_bill(args):
    return _cmd_mark(args, "billed")


def cmd_eat(args):
    return _cmd_mark(args, "ate")


def cmd_pending(args):
    return _cmd_mark(args, "pending")


def cmd_edit(args):
    e = write_edit(_root(args), _user(args), args.ref, job=args.job,
                   description=args.description, start=args.start, end=args.end,
                   status=args.status)
    print(f"{e['ref']}: {e['job']} - {e['description'] or '(no description)'} [{e['status']}]")
    return 0


def cmd_add(args):
    ref, _ = write_add(_root(args), _user(args), args.job, " ".join(args.description),
                       args.start, args.end, status=args.status)
    print(f"added {ref} for {_user(args)}")
    return 0


def cmd_index(args):
    t = _timer(args, require_user=False)
    print(t.summary_text() or "no entries yet")
    if t.warnings():
        print("run `timr lint` for details")
    return 0


def cmd_lint(args):
    rows = _timer(args, require_user=False).warnings(include_info=args.all)
    for w in rows:
        print(f"{w['ref']} {w['code']} {w['message']}")
    return 1 if any(w["severity"] == "error" for w in rows) else 0


def cmd_people(args):
    names = users(_root(args))
    for name in names:
        print(name)
    if not names:
        print("no people yet")
    return 0


def cmd_fixedbid(args):
    issued = billing.as_date(args.issued) if args.issued else None
    number = create_fixed_bid(_root(args), args.client, args.job,
                              " ".join(args.description), args.total, args.deposit,
                              issued=issued, terms=args.terms)
    print(f"created draft {number}")
    return 0


def cmd_server(args):
    from .server import run
    return run(_root(args), host=args.host, port=args.port)


def cmd_export(args):
    dest = Path(args.file) if args.file else Path.cwd() / \
        f"timr-backup-{datetime.now():%Y%m%d-%H%M%S}.zip"
    info = backup.export_zip(_root(args), dest)
    print(f"exported {info['files']} files ({info['bytes']:,} bytes) to {dest}")
    return 0


def cmd_import(args):
    src = Path(args.file)
    if not src.is_file():
        raise backup.BackupError(f"no such archive: {src}")
    stats = backup.import_zip(_root(args), src, overwrite=not args.skip_existing)
    print(f"imported: {backup.summary(stats)}")
    for name, why in stats["rejected"]:
        print(f"  refused {name}: {why}", file=sys.stderr)
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="timr", description="Time tracking in plain Markdown files.")
    ap.add_argument("--version", action="version", version=f"timr {__version__}")
    ap.add_argument("--root", help="data root (default: current directory)")
    ap.add_argument("-u", "--user", default=argparse.SUPPRESS,
                    help="person whose file to use (also accepted after the command)")
    person = argparse.ArgumentParser(add_help=False)
    person.add_argument("-u", "--user", default=argparse.SUPPRESS,
                        help="person whose file to use")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("start", parents=[person], help="start a timer for a job")
    p.add_argument("job", help="job code, e.g. THF/SSACT")
    p.add_argument("description", nargs="*")
    p.add_argument("--at", help="start then instead of now")
    p.set_defaults(fn=cmd_start)

    p = sub.add_parser("stop", parents=[person], help="stop a running timer")
    p.add_argument("ref", nargs="?", help="e.g. e12 (default: most recent open timer)")
    p.add_argument("--at", help="stop then instead of now")
    p.set_defaults(fn=cmd_stop)

    p = sub.add_parser("list", aliases=["hours"], parents=[person],
                       help="list hours with totals by day and job")
    p.add_argument("--job")
    p.add_argument("--status", choices=("pending", "billed", "ate", "all"), default="all")
    p.add_argument("--limit", type=int)
    p.set_defaults(fn=cmd_list)

    p = sub.add_parser("status", parents=[person], help="show the running timer and totals")
    p.set_defaults(fn=cmd_status)

    for name, status, helptext in (
        ("bill", "billed", "mark an entry billed"),
        ("eat", "ate", "mark an entry as eaten (worked, not billed)"),
        ("pending", "pending", "clear an entry's status"),
    ):
        p = sub.add_parser(name, parents=[person], help=helptext)
        p.add_argument("ref", help="e.g. e3, i4 or m5")
        p.set_defaults(fn=(lambda s: lambda a: _cmd_mark(a, s))(status))

    p = sub.add_parser("edit", parents=[person], help="edit one entry")
    p.add_argument("ref")
    p.add_argument("--job")
    p.add_argument("--description")
    p.add_argument("--start", help="new start; a time like 09:30 keeps the day")
    p.add_argument("--end", help="new end; '' makes it a running entry")
    p.add_argument("--status", choices=("pending", "billed", "ate"))
    p.set_defaults(fn=cmd_edit)

    p = sub.add_parser("add", parents=[person], help="add a completed entry by hand")
    p.add_argument("job")
    p.add_argument("description", nargs="*")
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--status", choices=("pending", "billed", "ate"), default="pending")
    p.set_defaults(fn=cmd_add)

    sub.add_parser("people", help="list the people with time files").set_defaults(fn=cmd_people)
    sub.add_parser("index", help="rebuild the index and summarize").set_defaults(fn=cmd_index)
    p = sub.add_parser("lint", help="print warnings as file:line code message")
    p.add_argument("--all", action="store_true")
    p.set_defaults(fn=cmd_lint)

    p = sub.add_parser("fixedbid", help="create a draft bill for a fixed-bid project")
    p.add_argument("client")
    p.add_argument("description", nargs="*")
    p.add_argument("--job", required=True, help="project job code, e.g. THF/FIXED-2026")
    p.add_argument("--total", type=float, required=True)
    p.add_argument("--deposit", type=float, default=0)
    p.add_argument("--issued", help="YYYY-MM-DD")
    p.add_argument("--terms", help="e.g. net30")
    p.set_defaults(fn=cmd_fixedbid)

    p = sub.add_parser("server", help="run the web UI")
    p.add_argument("--port", type=int, default=8716)
    p.add_argument("--host", default="127.0.0.1")
    p.set_defaults(fn=cmd_server)

    p = sub.add_parser("export", help="zip up all source files (never the index)")
    p.add_argument("file", nargs="?", help="archive to write (default: timr-backup-<timestamp>.zip)")
    p.set_defaults(fn=cmd_export)

    p = sub.add_parser("import", help="merge a timr .zip backup into the data root")
    p.add_argument("file", help="archive to read")
    p.add_argument("--skip-existing", action="store_true", help="don't overwrite files already present")
    p.set_defaults(fn=cmd_import)

    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except (WriteError, ValueError) as e:
        print(f"timr: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
