"""Weekly analytics review: per-video metrics (CSV export) -> a Markdown review with retention, swipe rate,
subscribers by series, medians by group, small-sample warnings and a keep / try / drop list.

Once a week the numbers decide what to make next. Read by eye, a table of 40 videos invites stories about one or
two of them. This tool writes the same review every week, from the same rules, and says when a number rests on
too few videos to mean much. It reads one CSV file and makes no network call.

Input: a CSV with one row per video (a fictional sample is ``examples/weekly_review/metrics.example.csv``). Headers
are matched case-insensitively, ignoring spaces, brackets and ``%``, so a Studio-style header such as
``Stayed to watch (%)`` works. Recognised columns (aliases in ``ALIASES``):

- ``title`` (required) and ``series`` (required; an empty cell becomes ``unknown``)
- ``language``, ``published`` (``YYYY-MM-DD``, ``YYYY-MM-DD HH:MM``, ``YYYY-MM-DDTHH:MM`` or ``Jan 5, 2026``),
  ``slot`` (a label such as ``09:30``; default: the hour of the published time, ``09:00`` for 09:30)
- ``views``, ``engaged_views``, ``stayed_pct`` (stayed to watch, %), ``avg_pct_viewed`` (average percentage
  viewed, %), ``subs_gained`` (may be negative), ``traffic_source`` (the main source of the video's views)

Missing values: an empty cell, ``n/a``, ``na``, ``-``, ``--`` or a dash (``–``, ``—``) is missing. A missing value
is left out of every median and total that uses it; it is never read as 0. Numbers may carry thousands commas and
a trailing ``%``. A row titled ``Total`` (the totals line of a Studio export) is skipped. Other columns are ignored
and listed in the review.

Definitions

- Retention: ``stayed_pct`` (of the people shown the Short in the feed, the share who stayed to watch) and
  ``avg_pct_viewed`` (the average share of the video's length that was watched; above 100 when viewers loop it).
- Swipe rate = 100 - ``stayed_pct``: the share who swiped away. It is only reported where ``stayed_pct`` is
  given. It is not estimated from engaged views, because engaged views and the feed impressions behind
  ``stayed_pct`` count different things.
- Subscribers per 1,000 views = total ``subs_gained`` / total ``views`` x 1000, over the videos that have both.
- A median or total built from fewer than ``min_n`` (default 8) videos is marked ``*``: direction only, not proof.

Keep / try / drop (per series; "all videos" = every row in the review):

- KEEP: median stayed % at or above the median of all videos AND subscribers per 1,000 views at or above that of
  all videos.
- DROP: median stayed % at least ``drop_gap`` points (default 10) below all videos AND subscribers per 1,000 views
  below half of all videos, with at least ``min_n`` videos. With fewer videos the series is TRY instead: too few
  to drop.
- TRY: everything else (mixed signals, missing data, or too few videos to drop).
- A KEEP with fewer than ``min_n`` videos is written "KEEP (direction only)".

    python -m videoengine.weekly_review examples/weekly_review/metrics.example.csv --week "5-11 Jan 2026"
    ... --from 2026-01-05 --to 2026-01-11 --out output/weekly_review.md
    ... --format json

Exit code 0 on success, 2 on bad input (unreadable file, missing required column, duplicate column, bad number or
date) or an ``--out`` path that would overwrite the input.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import re
import statistics
import sys
from pathlib import Path

MIN_N = 8
DROP_GAP = 10.0
DROP_SUBS_RATIO = 0.5
SMALL = "direction only, not proof"

FIELDS = ("title", "series", "language", "published", "slot", "views", "engaged_views", "stayed_pct",
          "avg_pct_viewed", "subs_gained", "traffic_source")
REQUIRED = ("title", "series")
NUMERIC = ("views", "engaged_views", "stayed_pct", "avg_pct_viewed", "subs_gained")
# Normalised header -> field. Normalising lowercases, drops "(%)", "%" and brackets, and joins words with "_".
ALIASES = {
    "title": "title", "video_title": "title",
    "series": "series", "playlist": "series",
    "language": "language", "lang": "language", "audio_language": "language",
    "published": "published", "published_date": "published", "publish_date": "published",
    "published_at": "published", "video_publish_time": "published", "publish_time": "published",
    "slot": "slot", "time_slot": "slot",
    "views": "views",
    "engaged_views": "engaged_views",
    "stayed_pct": "stayed_pct", "stayed_to_watch": "stayed_pct", "stayed": "stayed_pct",
    "avg_pct_viewed": "avg_pct_viewed", "average_percentage_viewed": "avg_pct_viewed",
    "average_percent_viewed": "avg_pct_viewed", "avg_viewed": "avg_pct_viewed",
    "subs_gained": "subs_gained", "subscribers_gained": "subs_gained", "subscribers": "subs_gained",
    "traffic_source": "traffic_source", "top_traffic_source": "traffic_source",
}
MISSING = {"", "n/a", "na", "-", "--", "\u2013", "\u2014", "none", "null"}
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DATE_FORMATS = ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                "%b %d, %Y", "%d %b %Y")


# ------------------------------------------------------------------ parsing
def normalise_header(h: str) -> str:
    """Lowercase, drop ``%`` and brackets, join words with ``_``: ``Stayed to watch (%)`` -> ``stayed_to_watch``."""
    h = h.strip().lower().replace("%", " ")
    return "_".join(re.sub(r"[^\w]+", " ", h).split())


def is_missing(v) -> bool:
    return v is None or (isinstance(v, str) and v.strip().lower() in MISSING)


def parse_number(v, field: str, where: str) -> float | None:
    """A number, or None when the cell is missing. Thousands commas and a trailing ``%`` are allowed."""
    if is_missing(v):
        return None
    s = str(v).strip().replace(",", "")
    if s.endswith("%"):
        s = s[:-1].strip()
    try:
        x = float(s)
    except ValueError:
        raise ValueError(f"{where}: {field} {v!r} is not a number (use n/a or - for a missing value)") from None
    if not math.isfinite(x):
        raise ValueError(f"{where}: {field} {v!r} is not a finite number")
    if field in ("views", "engaged_views") and x < 0:
        raise ValueError(f"{where}: {field} cannot be negative")
    if field == "stayed_pct" and not 0 <= x <= 100:
        raise ValueError(f"{where}: stayed_pct {v!r} must be between 0 and 100")
    if field == "avg_pct_viewed" and x < 0:   # can exceed 100 when viewers loop a Short
        raise ValueError(f"{where}: avg_pct_viewed cannot be negative")
    return x


def parse_published(v, where: str) -> tuple[dt.date | None, str | None]:
    """(date, ``HH:MM`` or None) from the published cell, or (None, None) when it is missing."""
    if is_missing(v):
        return None, None
    s = " ".join(str(v).split())
    for fmt in DATE_FORMATS:
        try:
            t = dt.datetime.strptime(s, fmt)  # noqa: DTZ007 - exports give local dates with no zone
        except ValueError:
            continue
        has_time = "%H" in fmt
        return t.date(), (t.strftime("%H:%M") if has_time else None)
    raise ValueError(f"{where}: published {v!r} is not a date (use YYYY-MM-DD, optionally with HH:MM)")


def map_headers(headers: list, where: str = "input") -> tuple[dict, list]:
    """(header -> field, ignored headers). Raises on a missing required column or two headers with one meaning."""
    mapping, ignored, seen = {}, [], {}
    for h in headers:
        if h is None:
            raise ValueError(f"{where}: a row has more cells than the header")
        f = ALIASES.get(normalise_header(h))
        if f is None:
            ignored.append(h)
            continue
        if f in seen:
            raise ValueError(f"{where}: columns {seen[f]!r} and {h!r} both mean {f}")
        seen[f] = h
        mapping[h] = f
    missing = [f for f in REQUIRED if f not in seen]
    if missing:
        raise ValueError(f"{where}: missing required column(s) {', '.join(missing)}")
    return mapping, ignored


def parse_rows(rows: list[dict], where: str = "input") -> dict:
    """Raw CSV rows (header -> cell) -> ``{"videos": [...], "ignored_columns": [...], "skipped_total_rows": n}``.

    Each video has every key in ``FIELDS`` plus ``date``, ``weekday`` and ``swipe_pct``; missing values are None."""
    if not rows:
        return {"videos": [], "ignored_columns": [], "skipped_total_rows": 0}
    for n, raw in enumerate(rows, start=2):   # row 1 is the header; DictReader puts extra cells under None
        if None in raw:
            raise ValueError(f"{where} row {n}: more cells than the header")
    mapping, ignored = map_headers(list(rows[0].keys()), where)
    videos, skipped = [], 0
    for n, raw in enumerate(rows, start=2):
        loc = f"{where} row {n}"
        cells = {f: raw.get(h) for h, f in mapping.items()}
        title = (cells.get("title") or "").strip()
        if title.lower() == "total":
            skipped += 1
            continue
        if not title:
            raise ValueError(f"{loc}: empty title")
        v = {f: None for f in FIELDS}
        v["title"] = title
        for f in ("series", "language", "traffic_source", "slot"):
            if f in cells and not is_missing(cells[f]):
                v[f] = " ".join(cells[f].split())
        v["series"] = v["series"] or "unknown"
        v["language"] = v["language"] or "unknown"
        for f in NUMERIC:
            if f in cells:
                v[f] = parse_number(cells[f], f, loc)
        date, time = parse_published(cells.get("published"), loc)
        v["published"] = date.isoformat() if date else None
        v["date"] = date
        v["weekday"] = WEEKDAYS[date.weekday()] if date else None
        if v["slot"] is None and time is not None:
            v["slot"] = time[:2] + ":00"
        v["swipe_pct"] = None if v["stayed_pct"] is None else round(100 - v["stayed_pct"], 6)
        videos.append(v)
    return {"videos": videos, "ignored_columns": ignored, "skipped_total_rows": skipped}


def load_csv(path: str | Path) -> dict:
    """Read a metrics CSV (a byte-order mark is fine) and parse it with ``parse_rows``."""
    p = Path(path)
    with p.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError(f"{p.name}: empty file")
        # Check the header line itself: DictReader keeps only the last of two identical headers.
        map_headers(list(reader.fieldnames), p.name)
        rows = list(reader)
        if not rows:
            return {"videos": [], "ignored_columns": [], "skipped_total_rows": 0}
    return parse_rows(rows, p.name)


def filter_dates(videos: list[dict], start: dt.date | None = None, end: dt.date | None = None) -> list[dict]:
    """Videos published from ``start`` to ``end`` (both inclusive). With a bound set, undated videos are dropped."""
    if start is None and end is None:
        return list(videos)
    return [v for v in videos if v["date"] is not None
            and (start is None or v["date"] >= start) and (end is None or v["date"] <= end)]


# ------------------------------------------------------------------ statistics
def _median(values: list) -> float | None:
    xs = [x for x in values if x is not None]
    return statistics.median(xs) if xs else None


def stat(videos: list[dict], field: str, how: str = "median") -> dict:
    """``{"value": median or sum (None when no value), "n": videos with the field}``."""
    xs = [v[field] for v in videos if v[field] is not None]
    if not xs:
        return {"value": None, "n": 0}
    return {"value": statistics.median(xs) if how == "median" else sum(xs), "n": len(xs)}


def _spread(videos: list[dict], field: str) -> dict:
    xs = [v[field] for v in videos if v[field] is not None]
    return {"n": len(xs), "median": _median(xs), "min": min(xs) if xs else None, "max": max(xs) if xs else None}


def subs_per_1k(videos: list[dict]) -> dict:
    """Total subscribers gained per 1,000 views, over the videos that have both numbers."""
    both = [v for v in videos if v["subs_gained"] is not None and v["views"] is not None]
    views = sum(v["views"] for v in both)
    value = None if views == 0 else sum(v["subs_gained"] for v in both) / views * 1000
    return {"value": value, "n": len(both)}


def group_stats(videos: list[dict], key: str) -> list[dict]:
    """One row per value of ``key`` (videos without a value are left out): n and the medians and totals."""
    groups: dict[str, list[dict]] = {}
    for v in videos:
        if v[key] is not None:
            groups.setdefault(v[key], []).append(v)
    if key == "weekday":
        order = sorted(groups, key=WEEKDAYS.index)
    elif key == "slot":
        order = sorted(groups)
    else:
        order = sorted(groups, key=lambda g: (-len(groups[g]), g.lower()))
    return [{"group": g, "n": len(groups[g]), **_summary(groups[g])} for g in order]


def _summary(vs: list[dict]) -> dict:
    stayed = stat(vs, "stayed_pct")
    return {
        "stayed_pct": stayed,
        # median(100 - x) == 100 - median(x); computed this way so the two columns always add up to 100 on screen
        "swipe_pct": {"value": None if stayed["value"] is None else 100 - stayed["value"], "n": stayed["n"]},
        "avg_pct_viewed": stat(vs, "avg_pct_viewed"),
        "views": stat(vs, "views"),
        "views_total": stat(vs, "views", "sum"),
        "engaged_views_total": stat(vs, "engaged_views", "sum"),
        "subs_total": stat(vs, "subs_gained", "sum"),
        "subs_median": stat(vs, "subs_gained"),
        "subs_per_1k": subs_per_1k(vs),
    }


def decide(series_row: dict, overall: dict, min_n: int = MIN_N, drop_gap: float = DROP_GAP) -> dict:
    """KEEP / TRY / DROP for one series row from ``group_stats``, against ``overall`` (``_summary`` of all videos).

    Rules are in the module docstring. Returns ``{"series", "decision", "reasons"}``."""
    s, o = series_row["stayed_pct"], overall["stayed_pct"]
    r, ro = series_row["subs_per_1k"], overall["subs_per_1k"]
    name = series_row["group"]
    if s["value"] is None or o["value"] is None or r["value"] is None or ro["value"] is None:
        return {"series": name, "decision": "TRY", "reasons": ["not enough data: stayed % or subscribers missing"]}
    gap = s["value"] - o["value"]
    small = min(s["n"], r["n"]) < min_n
    reasons = [f"median stayed {_f(s['value'])}% vs {_f(o['value'])}% for all videos ({gap:+.1f} points)",
               f"subscribers per 1k views {_f(r['value'], 2)} vs {_f(ro['value'], 2)}"]
    if gap >= 0 and r["value"] >= ro["value"]:
        decision = "KEEP"
    elif gap <= -drop_gap and r["value"] < ro["value"] * DROP_SUBS_RATIO:
        decision = "DROP"
    else:
        decision = "TRY"
        reasons.append("mixed signals: change one thing (hook, length or slot) and review again")
    if small:
        n = min(s["n"], r["n"])
        if decision == "DROP":
            decision = "TRY"
            reasons.append(f"only {_plural(n, 'video')}: too few to drop, {SMALL}")
        elif decision == "KEEP":
            decision = "KEEP (direction only)"
            reasons.append(f"only {_plural(n, 'video')}: {SMALL}")
        else:
            reasons.append(f"only {_plural(n, 'video')}: {SMALL}")
    return {"series": name, "decision": decision, "reasons": reasons}


def review(parsed: dict, min_n: int = MIN_N, drop_gap: float = DROP_GAP, week: str | None = None,
           start: dt.date | None = None, end: dt.date | None = None) -> dict:
    """The whole review as a dict (``to_markdown`` renders it). ``parsed`` comes from ``load_csv``/``parse_rows``."""
    if min_n < 1:
        raise ValueError("min_n must be 1 or more")
    if not math.isfinite(drop_gap) or drop_gap < 0:
        raise ValueError("drop_gap must be a finite number, 0 or more")
    videos = filter_dates(parsed["videos"], start, end)
    overall = _summary(videos)
    by = {k: group_stats(videos, k) for k in ("series", "language", "weekday", "slot", "traffic_source")}
    decisions = [decide(row, overall, min_n, drop_gap) for row in by["series"]]
    ranked = sorted((v for v in videos if v["stayed_pct"] is not None),
                    key=lambda v: (-v["stayed_pct"], v["title"].lower()))
    warnings = []   # one entry per group with at least one median or rate from fewer than min_n videos
    for key in ("series", "language", "weekday", "slot"):
        for row in by[key]:
            small = {m: row[m]["n"] for m in ("stayed_pct", "avg_pct_viewed", "subs_per_1k") if 0 < row[m]["n"] < min_n}
            if small:
                warnings.append({"by": key, "group": row["group"], "videos": row["n"], "metrics": small})
    return {
        "week": week,
        "from": start.isoformat() if start else None,
        "to": end.isoformat() if end else None,
        "min_n": min_n,
        "drop_gap": drop_gap,
        "videos": len(videos),
        "ignored_columns": parsed["ignored_columns"],
        "skipped_total_rows": parsed["skipped_total_rows"],
        "missing": {f: sum(v[f] is None for v in videos) for f in ("stayed_pct", "avg_pct_viewed", "views",
                                                                     "subs_gained", "published")},
        "overall": overall,
        "by": by,
        "decisions": decisions,
        "retention": {f: _spread(videos, f) for f in ("stayed_pct", "swipe_pct", "avg_pct_viewed")},
        "best": ranked[:3],
        "worst": ranked[-3:][::-1] if len(ranked) >= 6 else [],   # only when it cannot overlap "best"
        "small_sample": warnings,
    }


def review_csv(path: str | Path, **kw) -> str:
    """Library shortcut: a metrics CSV -> the Markdown review."""
    return to_markdown(review(load_csv(path), **kw))


# ------------------------------------------------------------------ output
METRIC_LABEL = {"stayed_pct": "stayed %", "avg_pct_viewed": "avg % viewed", "subs_per_1k": "subs per 1k views"}
GROUP_LABEL = {"series": "Series", "language": "Language", "weekday": "Weekday", "slot": "Slot",
               "traffic_source": "Traffic source"}


def _f(x, digits: int = 1) -> str:
    if x is None:
        return "-"
    return f"{x:,.{digits}f}"


def _c(s: dict, min_n: int, digits: int = 1) -> str:
    """A cell: the value, with ``*`` when it rests on fewer than ``min_n`` videos."""
    if s["value"] is None:
        return "-"
    return _f(s["value"], digits) + ("*" if s["n"] < min_n else "")


def _cell(v) -> str:
    return str(v).replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _table(rows: list[dict], label: str, min_n: int) -> list[str]:
    out = [(f"| {label} | Videos | Median stayed % | Median swipe % | Median avg % viewed | Median views "
            "| Subs | Subs per 1k views |"),
           "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        cells = [r["group"], f"{r['n']}{'*' if r['n'] < min_n else ''}", _c(r["stayed_pct"], min_n),
                 _c(r["swipe_pct"], min_n), _c(r["avg_pct_viewed"], min_n), _c(r["views"], min_n, 0),
                 _c(r["subs_total"], min_n, 0), _c(r["subs_per_1k"], min_n, 2)]
        out.append("| " + " | ".join(_cell(c) for c in cells) + " |")
    return out


def to_markdown(result: dict) -> str:
    m = result["min_n"]
    o = result["overall"]
    period = result["week"] or (f"{result['from'] or '...'} to {result['to'] or '...'}"
                                if result["from"] or result["to"] else "all rows in the file")
    note = f"`*` = fewer than {_plural(m, 'video')} behind the number: {SMALL}."
    lines = [f"# Weekly review: {period}", "",
             (f"{_plural(result['videos'], 'video')}. Views {_f(o['views_total']['value'], 0)}, engaged views "
              f"{_f(o['engaged_views_total']['value'], 0)}, subscribers gained {_f(o['subs_total']['value'], 0)}."),
             ""]
    if result["videos"] == 0:
        return "\n".join(lines + ["No videos in this period: nothing to review.", ""])
    miss = {k: n for k, n in result["missing"].items() if n}
    if miss:
        lines += ["Missing values (left out, never counted as 0): "
                  + ", ".join(f"{k} {n}" for k, n in miss.items()) + ".", ""]
    lines += [
        "## Definitions", "",
        "- **Stayed %**: of the people shown the Short in the feed, the share who stayed to watch.",
        ("- **Swipe %** = 100 - stayed %: the share who swiped away. Only where stayed % is given; it is not "
         "estimated from engaged views."),
        "- **Avg % viewed**: the average share of the video's length watched (above 100 when viewers loop it).",
        "- **Slot**: the `slot` column when given, else the hour of the published time (09:30 is in `09:00`).",
        "- **Subs per 1k views** = total subscribers gained / total views x 1000, over videos with both numbers.",
        f"- {note}", "",
        "## Retention", "",
        "| | Videos | Median | Min | Max |", "|---|---|---|---|---|"]
    for f, label in (("stayed_pct", "Stayed %"), ("swipe_pct", "Swipe %"), ("avg_pct_viewed", "Avg % viewed")):
        r = result["retention"][f]
        lines.append(f"| {label} | {r['n']} | {_c(o[f], m)} | {_f(r['min'])} | {_f(r['max'])} |")
    if result["best"]:
        lines += ["", "Highest stayed %: " + "; ".join(f"{_cell(v['title'])} ({_f(v['stayed_pct'])})"
                                                       for v in result["best"]) + "."]
    if result["worst"]:
        lines += ["", "Lowest stayed %: " + "; ".join(f"{_cell(v['title'])} ({_f(v['stayed_pct'])})"
                                                      for v in result["worst"]) + "."]
    lines += ["", "## Subscribers by series", "",
              "| Series | Videos | Subs | Median subs per video | Subs per 1k views |", "|---|---|---|---|---|"]
    for r in result["by"]["series"]:
        lines.append("| " + " | ".join(_cell(c) for c in (r["group"], f"{r['n']}{'*' if r['n'] < m else ''}",
                                                            _c(r["subs_total"], m, 0), _c(r["subs_median"], m),
                                                            _c(r["subs_per_1k"], m, 2))) + " |")
    lines += ["", note]
    for key in ("series", "language", "weekday", "slot"):
        lines += ["", f"## Medians by {key}", ""]
        if result["by"][key]:
            lines += _table(result["by"][key], GROUP_LABEL[key], m) + ["", note]
        else:
            lines.append(f"No {key} data.")
    if result["by"]["traffic_source"]:
        total = o["views_total"]["value"] or 0
        lines += ["", "## Views by traffic source", "", "| Traffic source | Videos | Views | Share of views |",
                  "|---|---|---|---|"]
        for r in result["by"]["traffic_source"]:
            v = r["views_total"]["value"]
            share = "-" if v is None or not total else f"{v / total * 100:.1f}%"
            lines.append("| " + " | ".join(_cell(c) for c in (r["group"], r["n"], _f(v, 0), share)) + " |")
    lines += ["", "## Small-sample warnings", ""]
    if result["small_sample"]:
        lines.append(f"Each of these rests on fewer than {_plural(m, 'video')}: {SMALL}.")
        lines.append("")
        for w in result["small_sample"]:
            parts = ", ".join(f"{METRIC_LABEL[k]} n = {n}" for k, n in w["metrics"].items())
            lines.append(f"- {w['by']} = {_cell(w['group'])} ({_plural(w['videos'], 'video')}): {parts}")
    else:
        lines.append(f"None: every median rests on {m} or more videos.")
    lines += ["", "## Keep / try / drop", "",
              (f"Rules (per series): KEEP when median stayed % is at or above all videos' median and subscribers "
               f"per 1k views are at or above all videos'. DROP when median stayed % is {_f(result['drop_gap'])} or "
               f"more points below and subscribers per 1k views are below half of all videos', with {m} or more "
               f"videos (fewer: TRY). Everything else: TRY."), "",
              "| Series | Decision | Why |", "|---|---|---|"]
    for d in result["decisions"]:
        lines.append(f"| {_cell(d['series'])} | **{d['decision']}** | {_cell('; '.join(d['reasons']))} |")
    for key in ("weekday", "slot"):
        best = _best(result["by"][key], m)
        if best:
            st = best["stayed_pct"]
            lines += ["", (f"Best {key} by median stayed %: {_cell(best['group'])} ({_f(st['value'])}%, "
                           f"{_plural(st['n'], 'video')}{'' if st['n'] >= m else ', ' + SMALL}).")]
    if result["ignored_columns"] or result["skipped_total_rows"]:
        lines += ["", "## Notes", ""]
        if result["ignored_columns"]:
            lines.append("- Columns ignored: " + ", ".join(_cell(c) for c in result["ignored_columns"]) + ".")
        if result["skipped_total_rows"]:
            lines.append(f"- Skipped {result['skipped_total_rows']} \"Total\" row(s).")
    return "\n".join(lines) + "\n"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _best(rows: list[dict], min_n: int) -> dict | None:
    rows = [r for r in rows if r["stayed_pct"]["value"] is not None]
    if len(rows) < 2:
        return None
    return max(rows, key=lambda r: (r["stayed_pct"]["value"], r["stayed_pct"]["n"]))


def to_json(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n"


# ------------------------------------------------------------------ CLI
def _date_arg(s: str, name: str) -> dt.date:
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        raise ValueError(f"{name} {s!r} is not a YYYY-MM-DD date") from None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Weekly analytics review from a per-video metrics CSV")
    ap.add_argument("csv", help="per-video metrics CSV")
    ap.add_argument("--week", help="label for the heading, e.g. '5-11 Jan 2026'")
    ap.add_argument("--from", dest="start", help="only videos published on or after YYYY-MM-DD")
    ap.add_argument("--to", dest="end", help="only videos published on or before YYYY-MM-DD")
    ap.add_argument("--min-n", type=int, default=MIN_N, help=f"videos needed before a number counts (default {MIN_N})")
    ap.add_argument("--drop-gap", type=float, default=DROP_GAP,
                    help=f"stayed %% points below all videos for DROP (default {DROP_GAP:g})")
    ap.add_argument("--format", choices=("md", "json"), default="md")
    ap.add_argument("--out", help="write the review here (default: print it)")
    a = ap.parse_args(argv)
    try:
        return _run(a)
    except (OSError, ValueError) as e:  # bad input: one line, no traceback
        print(f"error: {e}", file=sys.stderr)
        return 2


def _run(a: argparse.Namespace) -> int:
    if a.out and Path(a.out).resolve() == Path(a.csv).resolve():
        raise ValueError(f"--out {a.out} would overwrite the input: write the review somewhere else")
    if hasattr(sys.stdout, "reconfigure"):  # non-Latin titles on a Windows console
        sys.stdout.reconfigure(encoding="utf-8")
    start = _date_arg(a.start, "--from") if a.start else None
    end = _date_arg(a.end, "--to") if a.end else None
    if start and end and start > end:
        raise ValueError("--from is after --to")
    result = review(load_csv(a.csv), min_n=a.min_n, drop_gap=a.drop_gap, week=a.week, start=start, end=end)
    text = to_markdown(result) if a.format == "md" else to_json(result)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text, encoding="utf-8", newline="\n")
        counts = ", ".join(f"{d} {sum(x['decision'].startswith(d) for x in result['decisions'])}"
                           for d in ("KEEP", "TRY", "DROP"))
        print(f"{result['videos']} videos, {len(result['by']['series'])} series: {counts}; "
              f"{len(result['small_sample'])} small-sample warnings -> {a.out}")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
