"""SEO update tool: proposed title, description and tag changes -> a metadata-only diff as JSON.

Scheduled videos often get a keyword pass before they go public. This tool reads the metadata the upload step
already wrote (one ``jobs.json`` per video folder) and a file of proposed changes, then writes what would change:
per video, per field, old -> new, with the checks the new values fail. It only reads ``jobs.json`` files. It never
opens, moves or edits a video file, never rewrites ``jobs.json`` and makes no network or API call. Applying the
changes in YouTube Studio stays a human step.

Inputs

- A folder searched recursively for ``jobs.json``. Each file holds a list of jobs, or ``{"jobs": [...]}``. A job
  needs an ``id``; ``title``, ``description`` and ``tags`` may be missing (the old value is then ``null``).
- A changes file, JSON or CSV (see ``examples/seo_update/``):
  - JSON: ``{"<id>": {"title": ..., "description": ..., "tags": [...], "keyword": ...}}`` or a list of objects
    with an ``id``. Tags may also be one comma-separated string. A missing or ``null`` field means "no change".
  - CSV: header ``id,title,description,tags,keyword``. Tags are comma-separated inside the cell. An empty cell
    means "no change".
  Any other field or column is an error, so a typo such as ``tittle`` cannot vanish silently.

Values are compared after normalising: titles and tags trimmed, empty tags dropped, Windows line endings in
descriptions turned into ``\\n`` and outer whitespace trimmed. A field that is the same after that is left out of
the diff, and a video with no changed field is left out too.

Checks on the new values

- title: not empty, at most 100 characters, no ``<`` or ``>``, not all caps, no banned word
  (``videoengine.growth.check_title``).
- keyword first (optional): when a change has a ``keyword``, it must sit in the first 60 characters of the title,
  the part a phone shows (``videoengine.growth.front_loaded``). ``--require-keyword`` makes a keyword mandatory
  for every title change.
- question-only title (optional, ``--no-question-titles``): a title that is a bare question, with nothing but
  hashtags after the question mark.
- description: at most 5000 characters, no ``<`` or ``>``.
- tags: at most 500 characters as YouTube Studio counts them (``videoengine.shorts_standard.tag_cost``), no
  duplicates, no comma inside a tag, not emptied completely; ``--min-tags`` adds a minimum count.

    python -m videoengine.seo_update examples/seo_update/videos examples/seo_update/changes.example.json
    python -m videoengine.seo_update videos/ changes.csv --out output/seo_diff.json --no-question-titles

Exit code 0 when every change passes its checks, 1 when any check fails or a change names an unknown id, 2 on bad
input (unreadable file, unknown field, a CSV without an ``id`` column) or an ``--out`` path that would overwrite an
input (any ``jobs.json``, the changes file, or a path inside the jobs folder).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from videoengine.growth import check_title, front_loaded
from videoengine.shorts_standard import DEFAULTS as SHORTS_DEFAULTS, check_tags

FIELDS = ("title", "description", "tags")
CHANGE_KEYS = {"id", *FIELDS, "keyword"}
MAX_DESCRIPTION = 5000


# ------------------------------------------------------------------ normalising
def norm_title(v) -> str | None:
    return None if v is None else str(v).strip()


def norm_description(v) -> str | None:
    return None if v is None else str(v).replace("\r\n", "\n").replace("\r", "\n").strip()


def norm_tags(v) -> list[str] | None:
    if v is None:
        return None
    if isinstance(v, str):
        v = v.split(",")
    return [t.strip() for t in (str(x) for x in v) if t.strip()]


NORM = {"title": norm_title, "description": norm_description, "tags": norm_tags}


# ------------------------------------------------------------------ reading
def load_jobs(folder: str | Path) -> dict[str, dict]:
    """Every job in every ``jobs.json`` under ``folder``, by id: ``{"folder", "title", "description", "tags"}``."""
    root = Path(folder)
    if not root.is_dir():
        raise FileNotFoundError(f"not a folder: {root}")
    jobs: dict[str, dict] = {}
    for path in sorted(root.rglob("jobs.json")):
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        items = data.get("jobs") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ValueError(f"{path}: expected a list of jobs or {{\"jobs\": [...]}}")
        rel = path.parent.relative_to(root).as_posix() or "."
        for n, job in enumerate(items):
            vid = str(job.get("id", "")).strip() if isinstance(job, dict) else ""
            if not vid:
                raise ValueError(f"{path}: job {n} has no id")
            if vid in jobs:
                raise ValueError(f"{path}: duplicate id {vid!r} (also in {jobs[vid]['folder']})")
            jobs[vid] = {"folder": rel, **{f: NORM[f](job.get(f)) for f in FIELDS}}
    return jobs


def load_changes(path: str | Path) -> dict[str, dict]:
    """Proposed changes by id. Only fields that are present (and, in CSV, non-empty) are kept."""
    p = Path(path)
    out: dict[str, dict] = {}

    def add(vid, row, where):
        if not isinstance(row, dict):
            raise ValueError(f"{where}: expected an object of field changes")
        vid = str(vid or "").strip()
        if not vid:
            raise ValueError(f"{where}: change has no id")
        if vid in out:
            raise ValueError(f"{where}: duplicate change for {vid!r}")
        extra = sorted(str(k) for k in row if k not in CHANGE_KEYS)
        if extra:
            raise ValueError(f"{where}: unknown field(s) {', '.join(extra)} (allowed: title, description, tags, "
                             f"keyword)")
        ch = {f: NORM[f](row[f]) for f in FIELDS if row.get(f) is not None}
        kw = str(row.get("keyword") or "").strip()
        if kw:
            ch["keyword"] = kw
        out[vid] = ch

    if p.suffix.lower() == ".csv":
        with open(p, encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            header = [h.strip() for h in reader.fieldnames or []]
            if "id" not in header:
                raise ValueError(f"{p}: the header needs an id column (id,title,description,tags,keyword)")
            reader.fieldnames = header
            for r in reader:
                cells = {k: (v if isinstance(v, str) and v.strip() else None) for k, v in r.items() if k}
                add(r.get("id"), cells, f"{p} line {reader.line_num}")
    else:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            for vid, row in data.items():
                add(vid, row or {}, f"{p} [{vid}]")
        elif isinstance(data, list):
            for n, row in enumerate(data):
                add(row.get("id") if isinstance(row, dict) else None, row, f"{p} item {n}")
        else:
            raise ValueError(f"{p}: expected an object or a list")
    return out


# ------------------------------------------------------------------ checks
def is_question_only(title: str) -> bool:
    """True for a bare question: one sentence ending in '?', with only hashtags after it."""
    words = [w for w in title.split() if not w.startswith("#")]
    text = " ".join(words).strip()
    if not text.endswith("?"):
        return False
    body = text[:-1].rstrip("?")
    return not any(s in body for s in ("?", ".", "!", ":", "|", " - ", "—"))


def check_change(field: str, new, keyword: str = "", banned: list[str] | None = None,
                 require_keyword: bool = False, no_question_titles: bool = False, min_tags: int = 0) -> list[str]:
    """Problems with one new value; an empty list means it passes."""
    if field == "title":
        probs = check_title(new, banned)
        if keyword and not front_loaded(new, keyword):
            probs.append(f"keyword {keyword!r} is not in the first 60 characters")
        elif require_keyword and not keyword:
            probs.append("no keyword given for the title change")
        if no_question_titles and is_question_only(new):
            probs.append("question-only title: add the keyword or a promise after the question")
        return probs
    if field == "description":
        probs = []
        if len(new) > MAX_DESCRIPTION:
            probs.append(f"{len(new)} characters (max {MAX_DESCRIPTION})")
        if "<" in new or ">" in new:
            probs.append("contains < or >")
        return probs
    if field == "tags":
        probs = check_tags(new, {**SHORTS_DEFAULTS, "min_tags": min_tags})
        if not new:
            probs.append("all tags removed")
        if any("," in t for t in new):
            probs.append("tag contains a comma (Studio splits it into two tags)")
        return probs
    raise ValueError(f"unknown field {field!r}")


# ------------------------------------------------------------------ diff
def build_diff(jobs: dict[str, dict], changes: dict[str, dict], banned: list[str] | None = None,
               require_keyword: bool = False, no_question_titles: bool = False, min_tags: int = 0) -> dict:
    """The metadata-only diff: changed fields per video with old, new and issues, plus a summary."""
    videos: dict[str, dict] = {}
    unknown = sorted(vid for vid in changes if vid not in jobs)
    n_issues = 0
    for vid in sorted(v for v in changes if v in jobs):
        job, ch = jobs[vid], changes[vid]
        fields: dict[str, dict] = {}
        for f in FIELDS:
            if f not in ch or ch[f] == job[f]:
                continue
            entry: dict = {"old": job[f], "new": ch[f]}
            if f == "tags":
                old_keys = {t.lower() for t in job[f] or []}
                new_keys = {t.lower() for t in ch[f]}
                entry["added"] = [t for t in ch[f] if t.lower() not in old_keys]
                entry["removed"] = [t for t in job[f] or [] if t.lower() not in new_keys]
            issues = check_change(f, ch[f], ch.get("keyword", ""), banned, require_keyword,
                                  no_question_titles, min_tags)
            if issues:
                entry["issues"] = issues
                n_issues += len(issues)
            fields[f] = entry
        if fields:
            videos[vid] = {"folder": job["folder"], "fields": fields}
    return {
        "summary": {
            "videos_in_folder": len(jobs),
            "changes_proposed": len(changes),
            "videos_changed": len(videos),
            "fields_changed": sum(len(v["fields"]) for v in videos.values()),
            "unchanged": len(changes) - len(unknown) - len(videos),
            "unknown_ids": len(unknown),
            "issues": n_issues,
        },
        "videos": videos,
        "unknown_ids": unknown,
    }


# ------------------------------------------------------------------ CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Metadata-only diff of proposed SEO changes against jobs.json files")
    ap.add_argument("folder", help="folder searched recursively for jobs.json")
    ap.add_argument("changes", help="proposed changes, .json or .csv")
    ap.add_argument("--out", help="write the diff here (default: print it)")
    ap.add_argument("--require-keyword", action="store_true", help="every title change must name a keyword")
    ap.add_argument("--no-question-titles", action="store_true", help="flag titles that are only a question")
    ap.add_argument("--min-tags", type=int, default=0, help="flag tag lists shorter than this")
    a = ap.parse_args(argv)
    try:
        return _run(a)
    except (OSError, ValueError) as e:  # bad input: one line, no traceback (JSONDecodeError is a ValueError)
        print(f"error: {e}", file=sys.stderr)
        return 2


def _guard_out(out: Path, folder: str, changes: str) -> None:
    """Refuse an --out path that would overwrite an input."""
    o = out.resolve()
    if o.name.lower() == "jobs.json" or o == Path(changes).resolve() or Path(folder).resolve() in o.parents:
        raise ValueError(f"--out {out} would overwrite an input: write the diff outside the jobs folder")


def _run(a: argparse.Namespace) -> int:
    if a.out:
        _guard_out(Path(a.out), a.folder, a.changes)
    if hasattr(sys.stdout, "reconfigure"):  # non-Latin titles on a Windows console
        sys.stdout.reconfigure(encoding="utf-8")
    from videoengine.settings import banned_words  # the git-ignored banned_words.txt, if there is one

    diff = build_diff(load_jobs(a.folder), load_changes(a.changes), banned_words(), a.require_keyword,
                      a.no_question_titles, a.min_tags)
    text = json.dumps(diff, ensure_ascii=False, indent=2) + "\n"
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text, encoding="utf-8", newline="\n")
        s = diff["summary"]
        print(f"{s['videos_changed']} videos, {s['fields_changed']} fields changed, {s['unchanged']} unchanged, "
              f"{s['unknown_ids']} unknown ids, {s['issues']} issues -> {a.out}")
    else:
        sys.stdout.write(text)
    return 1 if diff["unknown_ids"] or diff["summary"]["issues"] else 0


if __name__ == "__main__":
    sys.exit(main())
