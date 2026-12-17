"""Trend sweep: score the day's candidate topics, check them against the stock, and decide BUILD, MOVE or SKIP.

A timely Short only helps if it airs before its date, and it only builds trust if its facts come from an official
source. The daily sweep is a short ritual: check a fixed list of official sources, write each candidate topic into a
table, check whether a made video already covers it, then decide. This tool does the mechanical half of that from
data files, so every decision comes with the same scored, written-down reasons. It reads files only: it changes
no queue, no ``jobs.json`` and no video, and makes no network call. Checking the sources and the search suggestions
stays a human step (``docs/trend-sweep-template.md`` is the daily template).

Inputs (fictional samples in ``examples/trend_sweep/``)

- Candidates, CSV or JSON (a list of objects, or ``{"candidates": [...]}``). Fields:
  ``id`` (optional, default ``c1``, ``c2``, ...), ``topic`` (required), ``event_date`` and ``deadline``
  (``YYYY-MM-DD``, optional), ``source_url``, ``search_suggest`` (did the phrase show up in search suggestions:
  yes/no), ``audience_fit`` (0-3), ``advice`` (yes when the topic could only be told as personal medical, financial
  or legal advice) and ``notes``. Any other field is an error, so a typo cannot vanish silently.
- A config JSON (``examples/trend_sweep/config.example.json``): ``official_domains`` (required) plus optional
  weights and thresholds, merged over ``DEFAULTS``.
- The stock: ``--titles`` text files (one title per line, or ``id<TAB>title``; ``#`` starts a comment) and/or
  ``--jobs`` folders searched for ``jobs.json``. Give every series: a topic is only "new" if no title in any of them
  covers it.
- Optional ``--queue``: the upload queue CSV used by ``videoengine.daily_cap`` (``when,item,lang,class,note``).

Rules

- Official source: the host of ``source_url`` must be an allowed domain or a subdomain of one. Matching is exact on
  dot-separated labels after lowercasing, IDNA-encoding and dropping the port and one trailing dot, so
  ``news.example.gov`` matches ``example.gov`` but ``evil-example.gov`` and ``example.gov.attacker.example`` do not.
  A URL with a user part (``https://example.gov@attacker.example/``), a backslash or whitespace, or without
  ``http://`` or ``https://``, is rejected: it is never official. Allowed domains need at least two labels and
  cannot be IP addresses.
- Score, 0-100 with the default weights, one column per part: urgency from the days to the nearest upcoming
  ``event_date`` or ``deadline`` (a step table), official source, search suggestion, audience fit per point.
  Without an official source the score is capped at ``unofficial_cap``, which must be below ``build_min`` and
  ``move_min``, so an unofficial topic can never be built or moved. A duplicate of the stock loses
  ``duplicate_penalty`` points, so new topics rank above repeats.
- Duplicate: normalised title tokens (case-folded, punctuation and stopwords dropped, a plural ``s`` trimmed)
  overlap with a stock title by at least ``duplicate_threshold`` (shared tokens / tokens in the shorter title, with
  at least two shared tokens when both titles have two or more). A one-word title or topic needs only that one
  word shared, so a stock title such as "Weather" matches every topic with "weather" in it. The best match is
  reported.
- Decision, first rule that applies: ``advice`` -> SKIP; every date already passed -> SKIP; duplicate -> MOVE (pull
  the matching stock item forward) when the score before the penalty reaches ``move_min``, else SKIP; otherwise
  BUILD when the score reaches ``build_min``, else SKIP. The table lists BUILD rows, then MOVE, then SKIP, each
  highest score first.
- Timely check: a queued item that airs after its event is flagged. The event comes from a candidate that matched
  the item by id (its ``event_date``, else its ``deadline``; the earliest when several candidates match the same
  item), or from ``event=YYYY-MM-DD`` in the queue row's note, which wins. Rows before ``--today`` are ignored.

    python -m videoengine.trend_sweep examples/trend_sweep/candidates.example.csv \\
        --config examples/trend_sweep/config.example.json --titles examples/trend_sweep/stock_titles.example.txt \\
        --queue examples/trend_sweep/queue.example.csv --today 2026-01-05
    ... --format csv --out output/sweep.csv

Exit code 0 when the timely check is clean, 1 when it flags a queued item, 2 on bad input (unreadable file, unknown
field, bad date, bad config) or an ``--out`` path that would overwrite an input.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import ipaddress
import json
import math
import re
import sys
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

CANDIDATE_KEYS = ("id", "topic", "event_date", "deadline", "source_url", "search_suggest", "audience_fit", "advice",
                  "notes")
DECISIONS = ("BUILD", "MOVE", "SKIP")

DEFAULTS: dict = {
    "official_domains": [],
    "weights": {
        # [max days to the event, points]: the first row whose max is >= the days left wins; later is 0 points
        "urgency": [[1, 35], [3, 30], [7, 20], [14, 10], [30, 5]],
        "official": 15,
        "search_suggest": 20,
        "audience_per_point": 10,   # audience_fit is 0-3
        "duplicate_penalty": 50,
    },
    "unofficial_cap": 40,
    "build_min": 60,
    "move_min": 50,
    "duplicate_threshold": 0.6,
    "stopwords": ["a", "an", "and", "are", "at", "be", "by", "do", "does", "for", "from", "how", "in", "is", "it",
                  "its", "new", "now", "of", "on", "or", "shorts", "the", "this", "to", "vs", "what", "when", "why",
                  "with", "you", "your"],
}
TRUE = {"yes", "y", "true", "1"}
FALSE = {"no", "n", "false", "0", ""}
EVENT_NOTE = re.compile(r"\bevent\s*[=:]\s*(\d{4}-\d{2}-\d{2})\b", re.I)


# ------------------------------------------------------------------ config
def load_config(path: str | Path | None = None, data: dict | None = None) -> dict:
    """``DEFAULTS`` with the JSON file (or ``data``) merged over them; ``weights`` is merged one level deep."""
    if data is None:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig")) if path else {}
    if not isinstance(data, dict):
        raise ValueError("config: expected a JSON object")
    cfg = json.loads(json.dumps(DEFAULTS))
    extra = sorted(k for k in data if k not in DEFAULTS)
    if extra:
        raise ValueError(f"config: unknown key(s) {', '.join(extra)}")
    for key, val in data.items():
        if key == "weights":
            if not isinstance(val, dict):
                raise ValueError("config: weights must be an object")
            bad = sorted(k for k in val if k not in DEFAULTS["weights"])
            if bad:
                raise ValueError(f"config: unknown weight(s) {', '.join(bad)}")
            cfg["weights"].update(val)
        else:
            cfg[key] = val
    if not isinstance(cfg["official_domains"], list):
        raise ValueError("config: official_domains must be a list of hosts")
    cfg["official_domains"] = [normalise_domain(d) for d in cfg["official_domains"]]
    if not cfg["official_domains"]:
        raise ValueError("config: official_domains is empty; list the sources you check")
    w = cfg["weights"]
    steps = w["urgency"]
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    if (not isinstance(steps, list) or not steps
            or not all(isinstance(s, list) and len(s) == 2 and num(s[0]) and num(s[1]) and s[1] >= 0
                       for s in steps)
            or [s[0] for s in steps] != sorted(s[0] for s in steps)):
        raise ValueError("config: weights.urgency must be a non-empty [[max_days, points], ...] of finite numbers, "
                         "points >= 0, sorted by max_days")
    for name in ("official", "search_suggest", "audience_per_point", "duplicate_penalty"):
        if not num(w[name]) or w[name] < 0:
            raise ValueError(f"config: weights.{name} must be a finite number >= 0")
    for name in ("unofficial_cap", "build_min", "move_min", "duplicate_threshold"):
        if not num(cfg[name]):
            raise ValueError(f"config: {name} must be a finite number")
    if not isinstance(cfg["stopwords"], list) or not all(isinstance(w, str) for w in cfg["stopwords"]):
        raise ValueError("config: stopwords must be a list of strings")
    if not cfg["unofficial_cap"] < min(cfg["build_min"], cfg["move_min"]):
        raise ValueError("config: unofficial_cap must be below build_min and move_min (official sources only)")
    if not 0 < cfg["duplicate_threshold"] <= 1:
        raise ValueError("config: duplicate_threshold must be in (0, 1]")
    cfg["stopwords"] = {_fold(s) for s in cfg["stopwords"]}
    return cfg


# ------------------------------------------------------------------ official-source rule
def _idna(host: str) -> str:
    """Lowercased ASCII form of a host, with at most one trailing dot dropped.

    IDNA encoding comes first, so the full-width and ideographic dots become ``.`` before the one trailing dot of a
    fully qualified name is removed; ``example.gov..`` and empty labels are rejected.
    """
    h = host.strip().lower()
    try:
        a = h.encode("idna").decode("ascii").lower() if h else ""
    except UnicodeError:
        raise ValueError(f"bad host {host!r}") from None
    if a.endswith("."):
        a = a[:-1]
    if not a or any(not label for label in a.split(".")):
        raise ValueError(f"bad host {host!r}")
    return a


def normalise_domain(d) -> str:
    """An allowed domain as a bare, lowercased ASCII host with at least two labels: no scheme, path, port, wildcard
    or IP address."""
    bad = f"config: official domain {d!r} must be a bare host such as example.gov"
    if not isinstance(d, str) or not d.strip() or any(c in d.strip() for c in "/:*@ []"):
        raise ValueError(bad)
    try:
        host = _idna(d)
    except ValueError:
        raise ValueError(bad) from None
    if "." not in host:
        raise ValueError(f"config: official domain {d!r} is a bare top-level name; give a full domain")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return host
    raise ValueError(f"config: official domain {d!r} is an IP address; give a domain name")


def source_host(url: str) -> tuple[str | None, str]:
    """``(host, problem)`` for a source URL; ``host`` is ``None`` when the URL cannot count as a source."""
    url = (url or "").strip()
    if not url:
        return None, "no source URL"
    if "\\" in url or any(c.isspace() or ord(c) < 32 for c in url):
        return None, "source URL contains a backslash, space or control character"
    try:
        parts = urlsplit(url)
        parts.port  # raises ValueError on a bad port
    except ValueError:
        return None, "source URL cannot be parsed"
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return None, "source URL needs http:// or https://"
    if "@" in parts.netloc:
        return None, "source URL has a user part before the host"
    if not parts.hostname:
        return None, "source URL has no host"
    try:
        return _idna(parts.hostname), ""
    except ValueError as e:
        return None, f"source URL: {e}"


def is_official(url: str, domains: list[str]) -> tuple[bool, str]:
    """``(official, reason)``: the URL's host equals an allowed domain or ends in ``.`` + one."""
    host, problem = source_host(url)
    if host is None:
        return False, problem
    for d in domains:
        if host == d or host.endswith("." + d):
            return True, f"official ({d})"
    return False, f"{host} is not an official domain"


# ------------------------------------------------------------------ duplicates
def _fold(s: str) -> str:
    return unicodedata.normalize("NFKC", str(s)).casefold()


def tokens(text: str, stopwords: set[str] | None = None) -> set[str]:
    """Normalised words: letters, marks and digits kept (so Devanagari words stay whole), the rest splits."""
    stop = DEFAULTS_STOP if stopwords is None else stopwords
    chars = [c if unicodedata.category(c)[0] in "LMN" else " " for c in _fold(text)]
    out = set()
    for t in "".join(chars).split():
        if t in stop:
            continue
        if t.isascii() and len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        if t not in stop:
            out.add(t)
    return out


DEFAULTS_STOP = {_fold(s) for s in DEFAULTS["stopwords"]}


def similarity(a: set[str], b: set[str]) -> float:
    """Shared tokens / tokens in the smaller set; 0 unless at least min(2, smaller size) tokens are shared."""
    if not a or not b:
        return 0.0
    shared = len(a & b)
    small = min(len(a), len(b))
    return shared / small if shared >= min(2, small) else 0.0


def best_match(topic: str, stock: list[dict], cfg: dict) -> dict | None:
    """The stock item most like ``topic`` at or above the threshold: ``{"id", "title", "source", "similarity"}``."""
    want = tokens(topic, cfg["stopwords"])
    best = None
    for item in stock:
        s = similarity(want, tokens(item["title"], cfg["stopwords"]))
        if s >= cfg["duplicate_threshold"] and (best is None or s > best["similarity"]):
            best = {**item, "similarity": round(s, 2)}
    return best


# ------------------------------------------------------------------ reading
def _date(v, field: str, where: str) -> dt.date | None:
    s = str(v or "").strip()
    if not s:
        return None
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return dt.date.fromisoformat(s)
    except ValueError:
        pass
    raise ValueError(f"{where}: {field} must be YYYY-MM-DD, got {s!r}")


def _bool(v, field: str, where: str) -> bool:
    if isinstance(v, bool):
        return v
    s = str(v if v is not None else "").strip().lower()
    if s in TRUE:
        return True
    if s in FALSE:
        return False
    raise ValueError(f"{where}: {field} must be yes or no, got {v!r}")


def _fit(v, where: str) -> int:
    s = str(v if v is not None else "").strip()
    if not s:
        return 0
    if isinstance(v, bool) or not re.fullmatch(r"[0-3]", s):
        raise ValueError(f"{where}: audience_fit must be 0, 1, 2 or 3, got {v!r}")
    return int(s)


def load_candidates(path: str | Path) -> list[dict]:
    """Candidate rows from CSV or JSON, validated and typed."""
    p = Path(path)
    if p.suffix.lower() == ".csv":
        with open(p, encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            header = [h.strip() for h in reader.fieldnames or []]
            if "topic" not in header:
                raise ValueError(f"{p}: the header needs a topic column ({','.join(CANDIDATE_KEYS)})")
            reader.fieldnames = header
            raw = [(r, f"{p} line {reader.line_num}") for r in reader]
    else:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict) and set(data) == {"candidates"}:
            data = data["candidates"]
        if not isinstance(data, list):
            raise ValueError(f"{p}: expected a list of candidates or {{\"candidates\": [...]}}")
        raw = [(r, f"{p} item {n}") for n, r in enumerate(data)]
    out, seen = [], set()
    for n, (row, where) in enumerate(raw, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"{where}: expected an object")
        extra = sorted(str(k) for k in row if k not in CANDIDATE_KEYS)
        if extra:
            raise ValueError(f"{where}: unknown field(s) {', '.join(extra)} (allowed: {', '.join(CANDIDATE_KEYS)})")
        topic = str(row.get("topic") or "").strip()
        if not topic:
            raise ValueError(f"{where}: topic is empty")
        cid = str(row.get("id") or "").strip() or f"c{n}"
        if cid in seen:
            raise ValueError(f"{where}: duplicate id {cid!r}")
        seen.add(cid)
        out.append({
            "id": cid, "topic": topic,
            "event_date": _date(row.get("event_date"), "event_date", where),
            "deadline": _date(row.get("deadline"), "deadline", where),
            "source_url": str(row.get("source_url") or "").strip(),
            "search_suggest": _bool(row.get("search_suggest"), "search_suggest", where),
            "audience_fit": _fit(row.get("audience_fit"), where),
            "advice": _bool(row.get("advice"), "advice", where),
            "notes": str(row.get("notes") or "").strip(),
        })
    return out


def load_titles(path: str | Path) -> list[dict]:
    """Stock titles from a text file: one title per line, or ``id<TAB>title``; blank lines and ``#`` lines skipped."""
    p = Path(path)
    out = []
    for n, line in enumerate(p.read_text(encoding="utf-8-sig").splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        vid, sep, title = line.partition("\t")
        if not sep:
            vid, title = f"{p.name}:{n}", line
        out.append({"id": vid.strip(), "title": title.strip(), "source": p.name})
    return out


def load_jobs_titles(folder: str | Path) -> list[dict]:
    """Stock titles from every ``jobs.json`` under ``folder`` (the format ``videoengine.seo_update`` reads)."""
    from videoengine.seo_update import load_jobs

    return [{"id": vid, "title": job["title"] or "", "source": f"{Path(folder).name}/{job['folder']}"}
            for vid, job in load_jobs(folder).items() if job["title"]]


def load_queue(path: str | Path) -> list[dict]:
    """Rows of the daily_cap queue CSV: ``when`` (``YYYY-MM-DD HH:MM``), ``item``, ``note``."""
    from videoengine.daily_cap import read_queue

    return [{"when": r.when, "date": dt.date.fromisoformat(r.date), "item": r.item, "note": r.note}
            for r in read_queue(path)]


# ------------------------------------------------------------------ scoring and decisions
def days_left(c: dict, today: dt.date) -> tuple[int | None, bool]:
    """``(days to the nearest upcoming date, every given date has passed)``."""
    dates = [d for d in (c["event_date"], c["deadline"]) if d is not None]
    upcoming = [(d - today).days for d in dates if d >= today]
    return (min(upcoming) if upcoming else None), bool(dates) and not upcoming


def urgency_points(days: int | None, steps: list[list]) -> int | float:
    if days is None:
        return 0
    for max_days, points in steps:
        if days <= max_days:
            return points
    return 0


def score(c: dict, cfg: dict, today: dt.date, stock: list[dict]) -> dict:
    """One scored row with every component, the duplicate match and a decision with reasons."""
    w = cfg["weights"]
    days, passed = days_left(c, today)
    dates = [d for d in (c["event_date"], c["deadline"]) if d is not None]
    date_used = today + dt.timedelta(days=days) if days is not None else (max(dates) if dates else None)
    official, source_reason = is_official(c["source_url"], cfg["official_domains"])
    parts = {
        "urgency": urgency_points(days, w["urgency"]),
        "official": w["official"] if official else 0,
        "search": w["search_suggest"] if c["search_suggest"] else 0,
        "audience": w["audience_per_point"] * c["audience_fit"],
    }
    raw = sum(parts.values())
    capped = raw if official else min(raw, cfg["unofficial_cap"])
    match = best_match(c["topic"], stock, cfg) if stock else None
    penalty = w["duplicate_penalty"] if match else 0
    final = max(0, capped - penalty)

    reasons = [source_reason]
    if not official and raw > capped:
        reasons.append(f"no official source: capped at {cfg['unofficial_cap']}")
    if c["advice"]:
        decision = "SKIP"
        reasons.append("advice topic: facts only, never personal medical, financial or legal advice")
    elif passed:
        decision = "SKIP"
        reasons.append("date has passed")
    elif match:
        reasons.append(f"already covered by {match['id']} ({match['source']}, similarity {match['similarity']})")
        if capped >= cfg["move_min"]:
            decision = "MOVE"
            when = f" to air on or before {today + dt.timedelta(days=days)}" if days is not None else ""
            reasons.append(f"pull {match['id']} forward{when}; do not rebuild")
        else:
            decision = "SKIP"
            reasons.append(f"score {capped} before the duplicate penalty is below move_min {cfg['move_min']}")
    elif final >= cfg["build_min"]:
        decision = "BUILD"
        reasons.append(f"score {final} reaches build_min {cfg['build_min']}")
    else:
        decision = "SKIP"
        reasons.append(f"score {final} is below build_min {cfg['build_min']}")
    return {
        "id": c["id"], "topic": c["topic"],
        "event_date": c["event_date"].isoformat() if c["event_date"] else "",
        "deadline": c["deadline"].isoformat() if c["deadline"] else "",
        "days_left": days, "date_used": date_used.isoformat() if date_used else "",
        "source_url": c["source_url"], "official": official,
        "search_suggest": c["search_suggest"], "audience_fit": c["audience_fit"], "advice": c["advice"],
        "parts": parts, "raw": raw, "capped": capped, "duplicate_penalty": penalty, "score": final,
        "match": match, "decision": decision, "reasons": reasons, "notes": c["notes"],
    }


def timely_check(queue: list[dict], rows: list[dict], candidates: list[dict], today: dt.date) -> list[dict]:
    """Queued items (from ``today`` on) that air after their event."""
    events: dict[str, tuple[dt.date, str]] = {}
    by_id = {c["id"]: c for c in candidates}
    for r in rows:  # the event_date, else the deadline; the earliest when several candidates match one item
        c = by_id[r["id"]]
        ev = c["event_date"] or c["deadline"]
        if r["match"] and ev and (r["match"]["id"] not in events or ev < events[r["match"]["id"]][0]):
            events[r["match"]["id"]] = (ev, f"candidate {r['id']}")
    flags = []
    for q in queue:
        if q["date"] < today:
            continue
        m = EVENT_NOTE.search(q["note"])
        if m:
            try:
                event, why = dt.date.fromisoformat(m.group(1)), "queue note"
            except ValueError:
                raise ValueError(f"queue item {q['item']}: bad event date {m.group(1)!r} in the note") from None
        elif q["item"] in events:
            event, why = events[q["item"]]
        else:
            continue
        if q["date"] > event:
            flags.append({"item": q["item"], "when": q["when"], "event_date": event.isoformat(), "from": why,
                          "days_late": (q["date"] - event).days})
    return flags


def sweep(candidates: list[dict], cfg: dict, today: dt.date, stock: list[dict],
          queue: list[dict] | None = None) -> dict:
    """The research table (BUILD, then MOVE, then SKIP; highest score first), the timely flags and a summary."""
    rows = [score(c, cfg, today, stock) for c in candidates]
    rows.sort(key=lambda r: (DECISIONS.index(r["decision"]), -r["score"], r["days_left"] if r["days_left"] is not None else 10**6, r["id"]))
    for n, r in enumerate(rows, start=1):
        r["rank"] = n
    flags = timely_check(queue or [], rows, candidates, today)
    sources: dict[str, int] = {}
    for s in stock:
        top = s["source"].split("/")[0]
        sources[top] = sources.get(top, 0) + 1
    return {
        "today": today.isoformat(),
        "summary": {"candidates": len(rows), **{d: sum(r["decision"] == d for r in rows) for d in DECISIONS},
                    "stock_titles": len(stock), "stock_sources": sources, "timely_flags": len(flags)},
        "rows": rows,
        "timely_flags": flags,
    }


# ------------------------------------------------------------------ output
COLUMNS = ["rank", "id", "topic", "event_date", "deadline", "date_used", "days_left", "official", "urgency", "official_pts",
           "search_pts", "audience_pts", "raw", "capped", "duplicate_penalty", "score", "match", "decision",
           "reasons", "source_url", "notes"]


def _flat(r: dict) -> dict:
    m = r["match"]
    return {
        "rank": r["rank"], "id": r["id"], "topic": r["topic"], "event_date": r["event_date"],
        "deadline": r["deadline"], "date_used": r["date_used"], "days_left": "" if r["days_left"] is None else r["days_left"],
        "official": "yes" if r["official"] else "no", "urgency": r["parts"]["urgency"],
        "official_pts": r["parts"]["official"], "search_pts": r["parts"]["search"],
        "audience_pts": r["parts"]["audience"], "raw": r["raw"], "capped": r["capped"],
        "duplicate_penalty": r["duplicate_penalty"], "score": r["score"],
        "match": f"{m['id']} ({m['similarity']})" if m else "", "decision": r["decision"],
        "reasons": "; ".join(r["reasons"]), "source_url": r["source_url"], "notes": r["notes"],
    }


# Text columns can hold anything a candidate file said; numeric columns are numbers the tool computed.
TEXT_COLUMNS = {"id", "topic", "event_date", "deadline", "date_used", "official", "match", "decision", "reasons",
                "source_url", "notes"}
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(v):
    """A text cell a spreadsheet would run as a formula gets a leading ``'``, so it opens as plain text."""
    return "'" + v if isinstance(v, str) and v.startswith(FORMULA_START) else v


def to_csv(result: dict) -> str:
    """The table as CSV. Text cells that start with ``= + - @``, a tab or a carriage return are prefixed with ``'``
    (formula injection); numeric columns, negative numbers included, are written as they are."""
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    for r in result["rows"]:
        w.writerow({k: _csv_safe(v) if k in TEXT_COLUMNS else v for k, v in _flat(r).items()})
    return buf.getvalue()


def _cell(v) -> str:
    return str(v).replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def to_markdown(result: dict) -> str:
    s = result["summary"]
    src = ", ".join(f"{k} {v}" for k, v in s["stock_sources"].items()) or "none given: duplicates NOT checked"
    lines = [f"# Trend sweep, {result['today']}", "",
             f"{s['candidates']} candidates: {s['BUILD']} BUILD, {s['MOVE']} MOVE, {s['SKIP']} SKIP. "
             f"Stock checked: {s['stock_titles']} titles ({src}).", "",
             "| # | Topic | Date | Days | Official | Urg | Off | Search | Fit | Subtotal | Dup | Score | Match | Decision "
             "| Reasons |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in result["rows"]:
        f = _flat(r)
        date = r["date_used"] or "-"   # the date days_left counted to (the latest one when all have passed)
        cells = [f["rank"], f"{r['id']}: {r['topic']}", date, f["days_left"] if f["days_left"] != "" else "-",
                 f["official"], f["urgency"], f["official_pts"], f["search_pts"], f["audience_pts"], f["capped"],
                 f"-{r['duplicate_penalty']}" if r["duplicate_penalty"] else "0", f["score"], f["match"] or "-",
                 f"**{r['decision']}**", f["reasons"]]
        lines.append("| " + " | ".join(_cell(c) for c in cells) + " |")
    lines += ["", "## Timely check", ""]
    if result["timely_flags"]:
        lines += ["| Item | Airs | Event | Days late | From |", "|---|---|---|---|---|"]
        for t in result["timely_flags"]:
            lines.append("| " + " | ".join(_cell(c) for c in (t["item"], t["when"], t["event_date"], t["days_late"],
                                                                  t["from"])) + " |")
    else:
        lines.append("No queued item airs after its event.")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Score sweep candidates, check the stock and decide BUILD/MOVE/SKIP")
    ap.add_argument("candidates", help="candidate topics, .csv or .json")
    ap.add_argument("--config", required=True, help="JSON with official_domains, weights and thresholds")
    ap.add_argument("--titles", action="append", default=[], help="stock titles file (repeatable)")
    ap.add_argument("--jobs", action="append", default=[], help="folder of jobs.json files (repeatable)")
    ap.add_argument("--queue", help="upload queue CSV (when,item,lang,class,note) for the timely check")
    ap.add_argument("--today", help="YYYY-MM-DD (default: today)")
    ap.add_argument("--format", choices=("md", "csv", "json"), default="md")
    ap.add_argument("--out", help="write the table here (default: print it)")
    a = ap.parse_args(argv)
    try:
        return _run(a)
    except (OSError, ValueError) as e:  # bad input: one line, no traceback
        print(f"error: {e}", file=sys.stderr)
        return 2


def _guard_out(a: argparse.Namespace) -> None:
    """Refuse an --out path that is an input file, a jobs.json, or inside a jobs folder."""
    o = Path(a.out).resolve()
    files = [a.candidates, a.config, *a.titles, *([a.queue] if a.queue else [])]
    if (o.name.lower() == "jobs.json" or any(o == Path(f).resolve() for f in files)
            or any(Path(j).resolve() == o or Path(j).resolve() in o.parents for j in a.jobs)):
        raise ValueError(f"--out {a.out} would overwrite an input: write the table somewhere else")


def _run(a: argparse.Namespace) -> int:
    if a.out:
        _guard_out(a)
    if hasattr(sys.stdout, "reconfigure"):  # non-Latin titles on a Windows console
        sys.stdout.reconfigure(encoding="utf-8")
    today = _date(a.today, "--today", "arguments") if a.today else dt.date.today()
    cfg = load_config(a.config)
    stock = [s for t in a.titles for s in load_titles(t)] + [s for j in a.jobs for s in load_jobs_titles(j)]
    queue = load_queue(a.queue) if a.queue else None
    if not stock:
        print("warning: no --titles or --jobs given, so no candidate was checked against the stock", file=sys.stderr)
    result = sweep(load_candidates(a.candidates), cfg, today, stock, queue)
    text = {"md": to_markdown, "csv": to_csv,
            "json": lambda r: json.dumps(r, ensure_ascii=False, indent=2) + "\n"}[a.format](result)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text, encoding="utf-8", newline="\n")
        s = result["summary"]
        print(f"{s['candidates']} candidates: {s['BUILD']} BUILD, {s['MOVE']} MOVE, {s['SKIP']} SKIP; "
              f"{s['timely_flags']} timely flags -> {a.out}")
    else:
        sys.stdout.write(text)
    return 1 if result["timely_flags"] else 0


if __name__ == "__main__":
    sys.exit(main())
