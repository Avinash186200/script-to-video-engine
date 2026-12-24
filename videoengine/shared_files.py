"""Safe edits to files that several builders share: append a line, or move one queue row to a new time.

When several builders work at once, the files they all touch (the upload queue, a build log, a notes file) are where
work gets lost: one builder sorts the queue while another appends to it, an editor turns LF into CRLF, a rewrite
drops a row nobody meant to drop. The rules here keep every change small enough to read in a diff:

- **Append only.** New lines go at the end; nothing above them is rewritten, reordered or sorted.
- **A queue edit changes only the date and time** at the start of one row, found by its item. The rest of the line,
  and every other line, stays byte for byte.
- **LF only.** A file with CRLF line endings, or a new line with a line break inside it, is refused rather than
  converted.
- **Back up first.** Every write copies the file to ``<name>.before_<tag>`` once; an existing backup is never
  overwritten, so the oldest copy survives.

The queue is the ``daily_cap`` CSV (``when,item,lang,class,note``; ``when`` is ``YYYY-MM-DD HH:MM``). Note that
``python -m videoengine.daily_cap --write`` rewrites and sorts the whole queue: that is a coordinator step, run when
no builder is writing. Builders use this module.

    python -m videoengine.shared_files retime output/queue.csv tip_07_en "2026-01-06 11:00" --tag move0106
    python -m videoengine.shared_files append output/queue.csv "2026-01-07 09:30,tip_08_en,en,general," --tag add08

Exit code 0 on success, 2 when a rule would be broken (nothing is written then).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import re
import shutil
import sys
from pathlib import Path

WHEN = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d")
TAG = re.compile(r"[A-Za-z0-9_-]+")


def is_time(text: str) -> bool:
    """True for a real ``YYYY-MM-DD HH:MM`` time (so not ``2026-13-45 99:99``)."""
    if not WHEN.fullmatch(text):
        return False
    try:
        dt.datetime.strptime(text, "%Y-%m-%d %H:%M")
    except ValueError:
        return False
    return True


def backup(path: str | Path, tag: str) -> Path:
    """Copy ``path`` to ``<name>.before_<tag>`` unless that backup already exists. Returns the backup path."""
    p = Path(path)
    if not TAG.fullmatch(tag or ""):
        raise ValueError("tag must be letters, digits, '-' or '_'")
    b = p.with_name(f"{p.name}.before_{tag}")
    if not b.exists():
        shutil.copy2(p, b)
    return b


def _read_lf(path: Path) -> bytes:
    raw = path.read_bytes()
    if b"\r" in raw:
        raise ValueError(f"{path}: has CR line endings; refusing to edit (convert it on purpose first)")
    if raw and not raw.endswith(b"\n"):
        raise ValueError(f"{path}: last line has no newline; refusing to append to it")
    return raw


def append_lines(path: str | Path, lines: list[str], tag: str) -> Path:
    """Add ``lines`` at the end of the file. Refuses a line break inside a line and a line that is already there."""
    p = Path(path)
    raw = _read_lf(p)
    existing = set(raw.decode("utf-8").split("\n"))
    for line in lines:
        if "\n" in line or "\r" in line or not line.strip():
            raise ValueError(f"not one non-empty line: {line!r}")
        if line in existing:
            raise ValueError(f"already in {p.name}: {line!r}")
    if len(set(lines)) != len(lines):
        raise ValueError("the same line is given twice")
    b = backup(p, tag)
    p.write_bytes(raw + "".join(f"{line}\n" for line in lines).encode("utf-8"))
    return b


def retime(path: str | Path, item: str, when: str, tag: str) -> tuple[str, Path]:
    """Change the time of the one queue row whose item is ``item``. Returns the old time and the backup path.

    Only the leading ``YYYY-MM-DD HH:MM`` of that row changes; its position in the file does not. Refuses when the
    item is on no row or on more than one, when the new time is malformed, and when another row already has it.
    """
    p = Path(path)
    if not is_time(when):
        raise ValueError(f"time must be YYYY-MM-DD HH:MM, got {when!r}")
    raw = _read_lf(p)
    lines = raw.decode("utf-8").split("\n")
    hits = []
    for n, line in enumerate(lines):
        row = next(csv.reader([line]), [])
        if len(row) > 1 and row[1].strip() == item:
            hits.append(n)
    if len(hits) != 1:
        raise ValueError(f"item {item!r} is on {len(hits)} rows (need exactly 1)")
    n = hits[0]
    old = lines[n][:16]
    if not is_time(old) or lines[n][16:17] != ",":
        raise ValueError(f"row {n + 1} does not start with a YYYY-MM-DD HH:MM time: {lines[n]!r}")
    if old == when:
        raise ValueError(f"{item} is already at {when}")
    taken = [m + 1 for m, line in enumerate(lines) if line.startswith(when + ",")]
    if taken:
        raise ValueError(f"{when} is already used on row {taken[0]}")
    lines[n] = when + lines[n][16:]
    b = backup(p, tag)
    p.write_bytes("\n".join(lines).encode("utf-8"))
    return old, b


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Append-only and time-only edits to shared files")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("retime", help="move one queue row to a new date and time, in place")
    r.add_argument("path")
    r.add_argument("item")
    r.add_argument("when", help="YYYY-MM-DD HH:MM")
    r.add_argument("--tag", required=True, help="backup suffix: <file>.before_<tag>")
    a_ = sub.add_parser("append", help="add lines at the end of a file")
    a_.add_argument("path")
    a_.add_argument("lines", nargs="+")
    a_.add_argument("--tag", required=True, help="backup suffix: <file>.before_<tag>")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        if a.cmd == "retime":
            old, b = retime(a.path, a.item, a.when, a.tag)
            print(f"{a.item}: {old} -> {a.when} (backup {b.name})")
        else:
            b = append_lines(a.path, a.lines, a.tag)
            print(f"appended {len(a.lines)} line(s) to {Path(a.path).name} (backup {b.name})")
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
