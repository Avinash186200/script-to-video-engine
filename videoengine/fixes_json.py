"""Apply reviewed text fixes to ``jobs.json`` files, one exact string at a time.

A review (an audit, a pre-air check) finds text problems in metadata that is already built: a wrong word in a
description, a pinned comment that needs one sentence changed, a tag to drop. Retyping those by hand into many files
is where new mistakes come from. Instead the reviewer writes each fix as data, and this tool applies them
mechanically and refuses anything that is not exact.

Fix format (a JSON file, or every fenced ``json`` block in a Markdown review):

    {"fixes": [{"id": "tip_07_en", "field": "description", "old": "...", "new": "...", "why": "..."}]}

A bare list of fix objects works too, and so does a row ``[id, field, old, new]`` or ``[id, field, old, new, why]``.

Rules

- ``old`` must occur **exactly once** in a text field, overlapping matches counted (``aa`` is twice in ``aaa``).
  Zero means the text has changed since the review; two or more means the fix is ambiguous. Both fail, with the
  count.
- A fix whose ``new`` contains its ``old`` (adding words around a phrase, hashtags before ``#Shorts``) fails as
  "already applied" when ``new`` is already in the field, so a second run cannot apply it again.
- In a list field (tags), ``old`` must be exactly one element. An empty ``new`` removes it; a ``new`` that is
  already in the list fails.
- Fixes to one field apply in order, each checked against the value the one before left.
- Protected fields are never edited by a text fix: ``id``, ``file``, ``captions``, ``cover`` and the audit marker
  field ``audit_marker``. ``--protect`` adds fields to that list; nothing removes one. Markers and files change
  only in the swap step.
- A replacement that would leave ``old`` in the result (``aab`` with ``ab`` -> ``b`` gives ``ab``) fails as not
  idempotent, since a re-run would apply it again.
- All or nothing per file: one failed fix and that file is not written.
- The file keeps its format: byte-order mark, indent, LF or CRLF, final newline, key order, and non-ASCII text as
  written (or ``\\uXXXX`` escapes, if that is how the file was saved). A file that this tool could not write back
  byte for byte unchanged (say, lists on one line) is refused, so the diff of a write is only the fixed lines.
  ``--allow-reformat`` writes it anyway.
- ``--write`` needs ``--tag``. Before the first write each file is copied to ``jobs.json.before_<tag>``; an
  existing backup is never overwritten, so the oldest copy survives a second run.

    python -m videoengine.fixes_json examples/parallel_builders/videos examples/parallel_builders/review.example.md
    python -m videoengine.fixes_json videos/ review.md --write --tag preair0105

Dry run by default. Exit code 0 when every fix applies, 1 when any fails or names an unknown id, 2 on bad input.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

PROTECTED = ("id", "file", "captions", "cover", "audit_marker")
BOM = b"\xef\xbb\xbf"
FENCE = re.compile(r"```json[ \t]*\r?\n(.*?)\r?\n[ \t]*```", re.S)


@dataclass
class Fix:
    id: str
    field: str
    old: str
    new: str
    why: str = ""


@dataclass
class JobsFile:
    path: Path
    data: object
    jobs: list
    bom: bool
    crlf: bool
    final_newline: bool
    indent: str | int | None
    ascii_only: bool
    original: bytes


@dataclass
class Result:
    path: Path
    applied: list[Fix] = field(default_factory=list)
    failed: list[tuple[Fix, str]] = field(default_factory=list)
    refused: str = ""
    written: bool = False
    backup: Path | None = None


# ------------------------------------------------------------------ reading fixes
def _to_fix(item, where: str) -> Fix:
    if isinstance(item, list):
        if len(item) not in (4, 5):
            raise ValueError(f"{where}: a fix row needs [id, field, old, new] or [id, field, old, new, why]")
        item = dict(zip(("id", "field", "old", "new", "why"), item))
    if not isinstance(item, dict):
        raise ValueError(f"{where}: a fix must be an object or a row")
    extra = sorted(set(item) - {"id", "field", "old", "new", "why"})
    if extra:
        raise ValueError(f"{where}: unknown key(s) {', '.join(extra)}")
    for k in ("id", "field", "old", "new"):
        if not isinstance(item.get(k), str):
            raise ValueError(f"{where}: {k!r} must be a string")
    if not item["old"]:
        raise ValueError(f"{where}: 'old' is empty; a fix replaces existing text")
    return Fix(item["id"].strip(), item["field"].strip(), item["old"], item["new"], str(item.get("why", "")))


def parse_fixes(data, where: str = "fixes") -> list[Fix]:
    """Fix objects from a parsed JSON value: ``{"fixes": [...]}`` or a bare list."""
    if isinstance(data, dict):
        if set(data) != {"fixes"}:
            raise ValueError(f"{where}: expected {{\"fixes\": [...]}}")
        data = data["fixes"]
    if not isinstance(data, list):
        raise ValueError(f"{where}: expected a list of fixes")
    return [_to_fix(item, f"{where} item {n}") for n, item in enumerate(data)]


def load_fixes(path: str | Path) -> list[Fix]:
    """Fixes from a ``.json`` file, or from every fenced ``json`` block of a Markdown file, in order."""
    p = Path(path)
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() != ".md":
        return parse_fixes(json.loads(text), str(p))
    blocks = FENCE.findall(text)
    if not blocks:
        raise ValueError(f"{p}: no ```json block with fixes")
    out: list[Fix] = []
    for n, block in enumerate(blocks, 1):
        try:
            data = json.loads(block)
        except json.JSONDecodeError as e:
            raise ValueError(f"{p}: json block {n} does not parse: {e}") from None
        out += parse_fixes(data, f"{p} block {n}")
    return out


# ------------------------------------------------------------------ reading and writing jobs.json
def _indent(text: str) -> str | int | None:
    for line in text.split("\n")[1:]:
        lead = line[: len(line) - len(line.lstrip(" \t"))]
        if lead:
            return lead if "\t" in lead else len(lead)
    return None


def read_jobs_file(path: str | Path) -> JobsFile:
    p = Path(path)
    raw = p.read_bytes()
    bom = raw.startswith(BOM)
    text = raw[len(BOM):].decode("utf-8") if bom else raw.decode("utf-8")
    data = json.loads(text)
    jobs = data.get("jobs") if isinstance(data, dict) else data
    if not isinstance(jobs, list):
        raise ValueError(f"{p}: expected a list of jobs or {{\"jobs\": [...]}}")
    lf_text = text.replace("\r\n", "\n")
    return JobsFile(p, data, jobs, bom, "\r\n" in text, text.endswith("\n"), _indent(lf_text),
                    text.isascii() and "\\u" in text, raw)


def render(jf: JobsFile) -> bytes:
    """The file's data in its own format: indent, escapes, line endings, final newline, BOM."""
    out = json.dumps(jf.data, ensure_ascii=jf.ascii_only, indent=jf.indent)
    if jf.final_newline:
        out += "\n"
    if jf.crlf:
        out = out.replace("\n", "\r\n")
    return (BOM if jf.bom else b"") + out.encode("utf-8")


def round_trips(jf: JobsFile) -> bool:
    """True when writing the unchanged data back gives the same bytes, so a write changes only the fixed lines."""
    return render(jf) == jf.original


def find_jobs(folder: str | Path) -> dict[str, Path]:
    """Job id -> the ``jobs.json`` that holds it, for every ``jobs.json`` under ``folder``."""
    root = Path(folder)
    if not root.is_dir():
        raise FileNotFoundError(f"not a folder: {root}")
    where: dict[str, Path] = {}
    for path in sorted(root.rglob("jobs.json")):
        for n, job in enumerate(read_jobs_file(path).jobs):
            vid = str(job.get("id", "")).strip() if isinstance(job, dict) else ""
            if not vid:
                raise ValueError(f"{path}: job {n} has no id")
            if vid in where:
                raise ValueError(f"{path}: duplicate id {vid!r} (also in {where[vid]})")
            where[vid] = path
    return where


# ------------------------------------------------------------------ applying
def count_overlapping(text: str, sub: str) -> int:
    """How often ``sub`` occurs in ``text``, overlapping matches included (``str.count`` skips those)."""
    n, i = 0, text.find(sub)
    while i != -1:
        n += 1
        i = text.find(sub, i + 1)
    return n


def apply_fix(job: dict, fix: Fix, protected=()) -> str:
    """Apply one fix to a job in place. Returns "" on success, else the reason it failed (the job is unchanged).

    ``protected`` adds fields to ``PROTECTED``; the fields in ``PROTECTED`` are protected whatever it says.
    """
    if fix.field in PROTECTED or fix.field in protected:
        return f"field {fix.field!r} is protected; it changes only in the swap step"
    if fix.field not in job:
        return f"field {fix.field!r} not in job"
    value = job[fix.field]
    if isinstance(value, str):
        if fix.old in fix.new and fix.new in value:
            return "already applied: the new text is already in the field"
        n = count_overlapping(value, fix.old)
        if n != 1:
            return f"old text found {n} times (need exactly 1)"
        result = value.replace(fix.old, fix.new)
        if fix.old not in fix.new and fix.old in result:
            return "not idempotent: the result would still contain the old text, so a re-run would apply it again"
        job[fix.field] = result
        return ""
    if isinstance(value, list):
        n = value.count(fix.old)
        if n != 1:
            return f"old element found {n} times (need exactly 1)"
        if fix.new and fix.new in value:
            return f"new element {fix.new!r} is already in the list"
        if fix.new:
            value[value.index(fix.old)] = fix.new
        else:
            value.remove(fix.old)
        return ""
    return f"field {fix.field!r} is {type(value).__name__}, not text or a list"


def apply_to_file(path: str | Path, fixes: list[Fix], protected=PROTECTED, write: bool = False, tag: str = "",
                  allow_reformat: bool = False) -> Result:
    """Apply every fix for this file. Writes (after a ``.before_<tag>`` backup) only if all of them apply."""
    jf = read_jobs_file(path)
    res = Result(jf.path)
    if not allow_reformat and not round_trips(jf):
        res.refused = "the file is not in the layout this tool writes; --allow-reformat to write it anyway"
    by_id = {str(j.get("id", "")).strip(): j for j in jf.jobs if isinstance(j, dict)}
    for fix in fixes:
        why = apply_fix(by_id[fix.id], fix, protected) if fix.id in by_id else f"no job {fix.id!r} in this file"
        if why:
            res.failed.append((fix, why))
        else:
            res.applied.append(fix)
    if not (write and res.applied) or res.failed or res.refused:
        return res
    if not re.fullmatch(r"[A-Za-z0-9_-]+", tag or ""):
        raise ValueError("--write needs --tag with letters, digits, '-' or '_' only (for the .before_<tag> backup)")
    backup = jf.path.with_name(f"{jf.path.name}.before_{tag}")
    if not backup.exists():
        shutil.copy2(jf.path, backup)
    jf.path.write_bytes(render(jf))
    res.written, res.backup = True, backup
    return res


def apply_all(folder: str | Path, fixes: list[Fix], protected=PROTECTED, write: bool = False, tag: str = "",
              allow_reformat: bool = False) -> tuple[list[Result], list[Fix]]:
    """Group fixes by file and apply them. Returns the per-file results and the fixes whose id is unknown."""
    where = find_jobs(folder)
    unknown = [f for f in fixes if f.id not in where]
    groups: dict[Path, list[Fix]] = {}
    for f in fixes:
        if f.id in where:
            groups.setdefault(where[f.id], []).append(f)
    return [apply_to_file(p, fs, protected, write, tag, allow_reformat) for p, fs in groups.items()], unknown


# ------------------------------------------------------------------ CLI
def _n(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Apply reviewed exact-string fixes to jobs.json files")
    ap.add_argument("folder", help="folder searched recursively for jobs.json")
    ap.add_argument("fixes", help="fixes as .json, or a Markdown review with ```json blocks")
    ap.add_argument("--write", action="store_true", help="write the files (default: dry run)")
    ap.add_argument("--tag", default="", help="backup suffix: jobs.json.before_<tag> (needed with --write)")
    ap.add_argument("--protect", help=f"comma-separated fields to protect as well as {','.join(PROTECTED)}")
    ap.add_argument("--allow-reformat", action="store_true", help="write a file even if its layout changes")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    extra = tuple(s.strip() for s in (a.protect or "").split(",") if s.strip())
    protected = tuple(dict.fromkeys((*PROTECTED, *extra)))
    try:
        if a.write and not re.fullmatch(r"[A-Za-z0-9_-]+", a.tag):
            raise ValueError("--write needs --tag with letters, digits, '-' or '_' only")
        fixes = load_fixes(a.fixes)
        results, unknown = apply_all(a.folder, fixes, protected, a.write, a.tag, a.allow_reformat)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    root = Path(a.folder)
    for r in results:
        rel = r.path.relative_to(root).as_posix()
        for f in r.applied:
            print(f"ok    {rel}  {f.id}.{f.field}  {f.old[:40]!r} -> {f.new[:40]!r}")
        for f, why in r.failed:
            print(f"FAIL  {rel}  {f.id}.{f.field}  {why}")
        if r.refused:
            print(f"NOT WRITTEN  {rel}  {r.refused}")
        elif r.failed:
            print(f"NOT WRITTEN  {rel}  {len(r.failed)} fix(es) failed")
        elif r.written:
            print(f"written {rel} (backup {r.backup.name})")
    for f in unknown:
        print(f"FAIL  unknown id {f.id!r}")
    n_ok = sum(len(r.applied) for r in results)
    n_fail = sum(len(r.failed) for r in results) + len(unknown)
    n_files = sum(r.written for r in results)
    mode = "written" if a.write else "dry run"
    print(f"{_n(len(fixes), 'fix', 'fixes')}: {n_ok} apply, {n_fail} fail; {_n(n_files, 'file', 'files')} written "
          f"({mode})")
    return 1 if n_fail or any(r.refused for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
