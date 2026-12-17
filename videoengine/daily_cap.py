"""Daily-cap scheduler: keep an upload queue to at most N new uploads per language per day.

The queue is a CSV file with a header row (see ``examples/upload_queue.example.csv``):

    when,item,lang,class,note
    2026-01-05 09:30,tip_01_en,en,news,
    2026-01-05 18:30,tip_01_hi,hi,general,

- ``when``  ``YYYY-MM-DD HH:MM`` slot.
- ``lang``  a language with a cap; rows whose language has no cap are left alone.
- ``class`` a priority class. Earlier in the priority order wins a slot; unknown classes go last.
  The ``fixed`` class (e.g. setting an old video private at a set time) is not an upload: it never moves and does
  not count toward the cap or block a slot time.
- ``note``  free text, kept as is.

From the start date on, each day and language keeps its ``cap`` best rows (priority class, then earliest original
date, then queue order). The rest carry over to the next day with room. A row that stays on its own day keeps its
time if free; a moved row, or one whose time is taken, gets the first free time in that language's slot list.
Rows before the start date are never touched.

    python -m videoengine.daily_cap examples/upload_queue.example.csv --start 2026-01-05 \\
        --cap en=3 --cap hi=3 --slots en=09:30,11:00,12:30,15:30 --slots hi=18:30,19:30,20:30,21:30 \\
        --order news,trend,general,swap                  # dry run: prints the moves
    ... --write                                          # rewrites the file, sorted by time
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

FIELDS = ["when", "item", "lang", "class", "note"]
FIXED = "fixed"


@dataclass
class Row:
    when: str
    item: str
    lang: str
    cls: str = ""
    note: str = ""

    @property
    def date(self) -> str:
        return self.when.split()[0]

    @property
    def time(self) -> str:
        return self.when.split()[1]


def read_queue(path: str | Path) -> list[Row]:
    with open(path, encoding="utf-8-sig", newline="") as f:  # -sig: a queue saved from Excel starts with a BOM
        rows = []
        for n, r in enumerate(csv.DictReader(f), start=2):
            when = (r.get("when") or "").strip()
            try:  # rewrite to the zero-padded form, since dates are compared as text
                when = dt.datetime.strptime(when, "%Y-%m-%d %H:%M").strftime("%Y-%m-%d %H:%M")
            except ValueError:
                raise ValueError(f"line {n}: 'when' must be YYYY-MM-DD HH:MM, got {when!r}") from None
            rows.append(Row(when, (r.get("item") or "").strip(), (r.get("lang") or "").strip(),
                            (r.get("class") or "").strip(), (r.get("note") or "").strip()))
    return rows


def write_queue(path: str | Path, rows: list[Row]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(FIELDS)
        for r in sorted(rows, key=lambda r: r.when):
            w.writerow([r.when, r.item, r.lang, r.cls, r.note])


def schedule(rows: list[Row], caps: dict[str, int], slots: dict[str, list[str]], order: list[str],
             start: str) -> list[tuple[str, str, str]]:
    """Re-date ``rows`` in place so no language has more than its cap of uploads on any day from ``start``.

    Returns the moves as ``(item, old when, new when)``.
    """
    slots = {lang: list(dict.fromkeys(ts)) for lang, ts in slots.items()}  # drop repeated times
    for lang, cap in caps.items():
        if cap < 1:
            raise ValueError(f"cap for {lang!r} must be at least 1")
        if len(slots.get(lang, [])) < cap:
            raise ValueError(f"{lang!r} needs at least {cap} slots for a cap of {cap}")
    rank = {c: i for i, c in enumerate(order)}
    movable = [(i, r) for i, r in enumerate(rows)
               if r.lang in caps and r.cls != FIXED and r.date >= start]
    if not movable:
        return []
    orig = {i: (r.date, r.when) for i, r in movable}
    key = lambda ir: (rank.get(ir[1].cls, len(order)), orig[ir[0]][0], ir[0])

    used = defaultdict(set)  # (date, lang) -> times taken
    carry: dict[str, list] = {lang: [] for lang in caps}
    last = max(r.date for _, r in movable)
    day = dt.date.fromisoformat(start)
    moves = []
    while True:
        ds = day.isoformat()
        for lang, cap in caps.items():
            todays = [ir for ir in movable if orig[ir[0]][0] == ds and ir[1].lang == lang]
            pool = sorted(carry[lang] + todays, key=key)
            keep, carry[lang] = pool[:cap], pool[cap:]
            for i, r in keep:
                t = orig[i][1].split()[1]
                if t in used[(ds, lang)] or orig[i][0] != ds:
                    t = next(s for s in slots[lang] if s not in used[(ds, lang)])
                used[(ds, lang)].add(t)
                r.when = f"{ds} {t}"
                if r.when != orig[i][1]:
                    moves.append((r.item, orig[i][1], r.when))
        if ds >= last and not any(carry.values()):
            return moves
        day += dt.timedelta(days=1)


def per_day(rows: list[Row], caps: dict[str, int], start: str) -> dict[tuple[str, str], int]:
    """Uploads per (date, language) from ``start``, not counting fixed rows."""
    out: dict[tuple[str, str], int] = defaultdict(int)
    for r in rows:
        if r.lang in caps and r.cls != FIXED and r.date >= start:
            out[(r.date, r.lang)] += 1
    return dict(out)


def _pairs(values: list[str], conv):
    out = {}
    for v in values:
        k, sep, rest = v.partition("=")
        if not sep or not k.strip():
            raise SystemExit(f"expected LANG=VALUE, got {v!r}")
        out[k.strip()] = conv(rest)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Cap new uploads per language per day; overflow carries forward")
    ap.add_argument("queue", help="CSV queue: when,item,lang,class,note")
    ap.add_argument("--start", default=dt.date.today().isoformat(), help="first day to cap (default today)")
    ap.add_argument("--cap", action="append", default=[], help="LANG=N, repeatable (e.g. en=3)")
    ap.add_argument("--slots", action="append", default=[], help="LANG=HH:MM,HH:MM,... repeatable")
    ap.add_argument("--order", default="", help="priority classes, best first (comma-separated)")
    ap.add_argument("--write", action="store_true", help="rewrite the queue file (default: dry run)")
    a = ap.parse_args(argv)
    caps = _pairs(a.cap, int)
    if not caps:
        raise SystemExit("give at least one --cap LANG=N")
    slots = _pairs(a.slots, lambda s: [x.strip() for x in s.split(",") if x.strip()])
    rows = read_queue(a.queue)
    try:
        moves = schedule(rows, caps, slots, [c.strip() for c in a.order.split(",") if c.strip()], a.start)
    except ValueError as e:
        raise SystemExit(str(e))
    for (d, lang), n in sorted(per_day(rows, caps, a.start).items()):
        print(f"{d} {lang} {n}")
    print(f"{len(moves)} moved")
    for item, old, new in moves:
        print(f"   {item}  {old} -> {new}")
    if a.write:
        write_queue(a.queue, rows)
        print("written", a.queue)
    return 0


if __name__ == "__main__":
    sys.exit(main())
