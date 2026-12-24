"""Hashtag and tag gate: the last check on a video's metadata before it is uploaded.

Builders write descriptions with a handful of hashtags; the house rule is a full line of them, and a gate is the
only way that holds when several builders work at once. This module checks every job in every ``jobs.json`` under a
folder and fails loudly, so the upload run can stop on it.

Hashtag line (the last paragraph of the description, every word starting with ``#``):

- it exists, and nothing comes after it;
- between ``min_hashtags`` and ``max_hashtags`` hashtags (default 20-30);
- each one: ``min_len``-``max_len`` characters after the ``#`` (default 3-26), only letters, marks, digits and
  ``_``, plus the zero-width joiner and non-joiner (so Devanagari and other scripts work), with at least one letter
  or digit, not only digits;
- no duplicates (case-insensitive) and no banned word inside any hashtag (``banned``, lowercase substrings, for
  brand or private names);
- it ends with ``tail``, in order (default ``["#Shorts"]``).

Tags: ``min_tags``-``max_tags`` tags (default 16-25), at most ``tag_cap`` characters as YouTube Studio counts them,
no duplicates or empty tags (``videoengine.shorts_standard.check_tags``).

Every limit is data; override any of them with a JSON file (``examples/parallel_builders/gate.example.json``).

    python -m videoengine.hashtag_gate examples/parallel_builders/videos \\
        --config examples/parallel_builders/gate.example.json
    python -m videoengine.hashtag_gate videos/ --only tip_07_en --only tip_07_hi

Reads files only. Exit code 0 when every job passes, 1 when any job fails, 2 on bad input.
"""
from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from pathlib import Path

from videoengine.fixes_json import read_jobs_file
from videoengine.shorts_standard import check_tags

DEFAULTS: dict = {
    "min_hashtags": 20,
    "max_hashtags": 30,
    "min_len": 3,
    "max_len": 26,
    "tail": ["#Shorts"],
    "banned": [],
    "min_tags": 16,
    "max_tags": 25,
    "tag_cap": 500,
}


def load_gate(path: str | Path | None = None) -> dict:
    """Defaults with the JSON file's keys over them. An unknown key is an error, so a typo cannot switch a check off."""
    cfg = dict(DEFAULTS)
    if path:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError(f"{path}: expected an object")
        extra = sorted(set(data) - set(DEFAULTS))
        if extra:
            raise ValueError(f"{path}: unknown key(s) {', '.join(extra)}")
        cfg.update(data)
    _validate(cfg, path or "gate config")
    cfg["banned"] = [b.lower() for b in cfg["banned"] if b.strip()]
    return cfg


_INTS = ("min_hashtags", "max_hashtags", "min_len", "max_len", "min_tags", "max_tags", "tag_cap")


def _validate(cfg: dict, where) -> None:
    """Every limit a whole number of 0 or more, each min at most its max, ``tail`` and ``banned`` lists of text."""
    for k in _INTS:
        v = cfg[k]
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise ValueError(f"{where}: {k} must be a whole number of 0 or more, got {v!r}")
    for lo, hi in (("min_hashtags", "max_hashtags"), ("min_len", "max_len"), ("min_tags", "max_tags")):
        if cfg[lo] > cfg[hi]:
            raise ValueError(f"{where}: {lo} ({cfg[lo]}) is more than {hi} ({cfg[hi]})")
    for k in ("tail", "banned"):
        if not isinstance(cfg[k], list) or not all(isinstance(x, str) for x in cfg[k]):
            raise ValueError(f"{where}: {k} must be a list of strings, got {cfg[k]!r}")
    bad = [t for t in cfg["tail"] if not t.startswith("#") or len(t) < 2 or " " in t]
    if bad:
        raise ValueError(f"{where}: tail entries must be hashtags, got {bad[0]!r}")


def _is_hashtag(word: str) -> bool:
    return word.startswith("#") and len(word) > 1


def hashtag_line(description: str) -> list[str] | None:
    """The hashtags of the description's last paragraph, or None when that paragraph is not all hashtags."""
    paras = [p.strip() for p in description.replace("\r\n", "\n").split("\n\n") if p.strip()]
    if not paras:
        return None
    words = paras[-1].split()
    return words if all(_is_hashtag(w) for w in words) else None


# Zero-width non-joiner and joiner: Indic scripts use them inside words to pick a letter form.
_JOINERS = {"\u200c", "\u200d"}


def _body_ok(body: str) -> bool:
    """Letters, marks, digits, ``_`` and joiners only, with at least one letter or digit (any script)."""
    allowed = all(ch == "_" or ch in _JOINERS or unicodedata.category(ch)[0] in "LMN" for ch in body)
    return allowed and any(unicodedata.category(ch)[0] in "LN" for ch in body)


def check_hashtags(tags: list[str], cfg: dict | None = None) -> list[str]:
    """Problems with one hashtag line; an empty list means it passes."""
    cfg = cfg or DEFAULTS
    out = []
    n = len(tags)
    if not cfg["min_hashtags"] <= n <= cfg["max_hashtags"]:
        out.append(f"{n} hashtags (need {cfg['min_hashtags']}-{cfg['max_hashtags']})")
    for h in tags:
        body = h[1:]
        if not cfg["min_len"] <= len(body) <= cfg["max_len"]:
            out.append(f"{h}: {len(body)} characters (need {cfg['min_len']}-{cfg['max_len']})")
        if not _body_ok(body):
            out.append(f"{h}: only letters, digits and _ after the #, with at least one letter or digit")
        elif body.isdigit():
            out.append(f"{h}: only digits")
        hits = [b for b in cfg["banned"] if b in body.lower()]
        if hits:
            out.append(f"{h}: banned word {hits[0]!r}")
    keys = [h.lower() for h in tags]
    dups = sorted({k for k in keys if keys.count(k) > 1})
    if dups:
        out.append(f"duplicate hashtags: {' '.join(dups)}")
    tail = list(cfg["tail"])
    if tail and tags[-len(tail):] != tail:
        out.append(f"line must end with {' '.join(tail)}")
    return out


def check_job(job: dict, cfg: dict | None = None) -> list[str]:
    """Every gate problem for one job: the hashtag line, then the tags."""
    cfg = cfg or DEFAULTS
    out = []
    desc = job.get("description")
    tags = hashtag_line(desc) if isinstance(desc, str) else None
    if tags is None:
        out.append("no hashtag line at the end of the description")
    else:
        out += check_hashtags(tags, cfg)
    job_tags = job.get("tags")
    if not isinstance(job_tags, list) or not all(isinstance(t, str) for t in job_tags):
        out.append("tags missing or not a list of text")
    else:
        out += [f"tags: {p}" for p in check_tags(job_tags, {"min_tags": cfg["min_tags"], "tag_cap": cfg["tag_cap"]})]
        if len(job_tags) > cfg["max_tags"]:
            out.append(f"tags: {len(job_tags)} tags (max {cfg['max_tags']})")
    return out


def gate_folder(folder: str | Path, cfg: dict | None = None, only: list[str] | None = None) -> dict[str, list[str]]:
    """Job id -> problems, for every job under ``folder`` (or only the ids in ``only``)."""
    root = Path(folder)
    if not root.is_dir():
        raise FileNotFoundError(f"not a folder: {root}")
    out: dict[str, list[str]] = {}
    for path in sorted(root.rglob("jobs.json")):
        for n, job in enumerate(read_jobs_file(path).jobs):
            vid = str(job.get("id", "")).strip() if isinstance(job, dict) else ""
            if not vid:
                raise ValueError(f"{path}: job {n} has no id")
            if vid in out:
                raise ValueError(f"{path}: duplicate id {vid!r}")
            if not only or vid in only:
                out[vid] = check_job(job, cfg)
    missing = sorted(set(only or []) - set(out))
    if missing:
        raise ValueError(f"no job with id {', '.join(missing)}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check hashtags and tags of every job before upload")
    ap.add_argument("folder", help="folder searched recursively for jobs.json")
    ap.add_argument("--config", help="gate JSON (limits, tail, banned words)")
    ap.add_argument("--only", action="append", default=[], help="check only this job id (repeatable)")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        results = gate_folder(a.folder, load_gate(a.config), a.only)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for vid, probs in results.items():
        print(f"{'OK  ' if not probs else 'FAIL'}  {vid}")
        for p in probs:
            print(f"        {p}")
    bad = sum(1 for p in results.values() if p)
    print(f"{len(results)} {'job' if len(results) == 1 else 'jobs'}: {len(results) - bad} pass, {bad} fail")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
