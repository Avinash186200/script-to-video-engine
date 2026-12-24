# Changelog

All notable changes to this repository are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.8.0] - 2026-12-24

### Added
- `docs/parallel-builders.md`: how several builders run at once without losing work. One file prefix per builder
  (fork a sibling's chain, never edit it; shared library files are read-only); shared files append-only, with a
  queue edit changing only one row's date and time, LF kept, a `.before_<tag>` backup and never a sort; builders
  stop at STAGED with the evidence in `STAGED.md`; an independent, read-only auditor gives PUBLISH-OK,
  FIX-THEN-PUBLISH or NOT-OK, with text fixes as JSON; then fixes, markers and the swap, in that order, with the
  originals kept. Also the re-cut lane (narrow scope, priority by air date, an upload hold and a fallback), the
  pre-air review with fixes as JSON, the gate before upload, a worked example and checklists per role.
- `videoengine.fixes_json`: reviewed text fixes (a JSON file, or every ```` ```json ```` block in a Markdown review)
  applied to `jobs.json` files. A text fix needs its `old` exactly once, overlapping matches counted; a list fix
  replaces or removes exactly one element. `id`, `file`, `captions`, `cover` and `audit_marker` are protected;
  `--protect` adds fields to that list and nothing removes one. All or nothing per file. The file keeps its
  byte-order mark, indent, LF or CRLF, final newline, key order and escapes; a file in another layout is refused
  unless `--allow-reformat`. Dry run by default; `--write --tag` makes a `.before_<tag>` backup once. A fix that was
  already applied fails: its `old` is gone, or, when `new` contains `old` (hashtags added before `#Shorts`), its
  `new` is already in the field ("already applied"); and a replacement that would leave `old` in the result fails as
  not idempotent. So running a review twice is safe. Exit code 1 on a failed fix or unknown id, 2 on bad input.
- `videoengine.hashtag_gate`: the pre-upload check of every job under a folder. The description must end in a
  hashtag line of 20-30 hashtags, each 3-26 characters after the `#` (letters, marks, digits and `_`, plus the
  zero-width joiner and non-joiner, so Indic and other scripts work), at least one letter or digit, not only digits,
  no duplicates, no banned word, ending with a set tail (default `#Shorts`); and 16-25 tags within Studio's
  500-character count. Every limit is data; an unknown config key, a limit that is not a whole number of 0 or more,
  a min above its max, or a `tail` or `banned` that is not a list of strings is an error. Exit code 1 when any job
  fails, 2 on bad input.
- `videoengine.shared_files`: `append` adds lines at the end of a shared file and `retime` moves one queue row to a
  new date and time in place (a real date and time: `2026-13-45 99:99` is refused). Both refuse CRLF files, a line
  with a line break, a duplicate line, an item on no row or several rows, and a time already in use, and back up to
  `.before_<tag>` once before writing.
- Fictional sample inputs in `examples/parallel_builders/`, `tests/test_fixes_json.py`,
  `tests/test_hashtag_gate.py`, `tests/test_shared_files.py`, a README section and a section in
  `docs/growth-tooling.md`.

## [1.7.0] - 2026-12-21

### Added
- `videoengine.weekly_review`: a per-video metrics CSV -> a Markdown (or JSON) weekly review. Retention as
  stayed-to-watch % and average % viewed; swipe rate defined as 100 - stayed %, only where stayed % is given;
  subscribers and subscribers per 1,000 views by series; medians by series, language, weekday and slot; views by
  traffic source; the best and worst videos by stayed %. Every number from fewer than 8 videos (`--min-n`) is
  marked `*` and listed as "direction only, not proof". A keep / try / drop line per series from written rules
  (`--drop-gap`, default 10 points); a series with fewer than 8 videos is never dropped. Studio-style headers
  work; missing values (`n/a`, dashes, empty cells) are left out, never read as 0; a `Total` row is skipped.
  `--from` / `--to` filter by published date. Reads one file only. Exit code 2 on bad input or an `--out` path
  that is the input.
- `docs/weekly-review-template.md`: the weekly routine (export, run, read, decide) and its rules.
- A fictional sample, `examples/weekly_review/metrics.example.csv`, `tests/test_weekly_review.py`, a README section
  and a new section in `docs/growth-tooling.md`.

## [1.6.0] - 2026-12-17

### Added
- `videoengine.trend_sweep`: the daily sweep of candidate topics (CSV or JSON) -> a ranked research table in
  Markdown, CSV or JSON with a decision per topic: BUILD, MOVE (pull a made video forward) or SKIP, with reasons.
  The score has one column per part: urgency from the days to the event or deadline, official source, search
  suggestion and audience fit; weights and thresholds are data (`examples/trend_sweep/config.example.json`).
  Official-source rule: the source host must be an allowed domain or a subdomain of one (exact label match after
  lowercasing and IDNA; look-alike hosts, user parts, backslashes and missing schemes fail), and without one the
  score is capped below the build threshold. Duplicate check by token overlap against every stock title given
  (`--titles` files and `--jobs` folders), reporting the matching item. Timely check over the `daily_cap` queue:
  queued items that air after their event. Reads files only. Exit code 1 on a timely flag, 2 on bad input or an
  `--out` path that would overwrite an input.
- `docs/trend-sweep-template.md`: the daily template (sources checked, research table, stock check, decisions,
  timely check) and the rules.
- Fictional sample inputs in `examples/trend_sweep/`, `tests/test_trend_sweep.py`, a README section and a new
  section in `docs/growth-tooling.md`.
- Trend sweep details: only one trailing dot of a host is dropped, after IDNA encoding (so `example.gov..` is
  rejected and a full-width trailing dot counts as one dot). Official domains must be full domain names (not a bare
  top-level name or an IP address); config numbers must be finite, urgency points 0 or more, stopwords strings.
  The timely check uses the earliest matching event, falling back to the deadline. The Markdown Date column (CSV
  `date_used`) is the date the days were counted to. CSV text cells that start with `= + - @` are prefixed with
  `'` against formula injection.

### Fixed
- `videoengine.daily_cap.read_queue` accepts a queue saved with a byte-order mark (Excel's "CSV UTF-8").

## [1.5.0] - 2026-12-10

### Added
- `videoengine.seo_update`: proposed title, description and tag changes (JSON or CSV) against a folder of
  per-video `jobs.json` files -> a metadata-only JSON diff, per video and field, old -> new. Unchanged fields are
  left out after normalising whitespace and line endings. New values are checked: title rules from
  `growth.check_title`, an optional keyword-first rule and question-only rule, description length, and tags under
  Studio's 500-character count (`shorts_standard.tag_cost`). Reads `jobs.json` only; never opens a video file and
  makes no API call. Exit code 1 on any failed check or unknown id, 2 on bad input or an `--out` path that
  would overwrite an input.
- Fictional sample inputs in `examples/seo_update/`, `tests/test_seo_update.py`, a README section and a new
  section in `docs/growth-tooling.md`.

## [1.4.0] - 2026-12-07

### Added
- `videoengine.shorts_standard`: hook check (word limit per language, no "X vs Y" hooks), spoken and description
  call to action added once, the about sentence, and a tag builder capped at YouTube Studio's 500-character limit
  as Studio counts it (characters + commas + 2 per tag with a space). Every string is data:
  `examples/shorts_standard.example.json`.
- `videoengine.daily_cap`: per-language daily upload cap with priority classes, overflow carry and slot lists,
  over a CSV queue (`examples/upload_queue.example.csv`). Dry run by default; `--write` rewrites the queue.
- `tests/test_shorts_standard.py`, `tests/test_daily_cap.py` and two new sections in `docs/growth-tooling.md`.

## [1.3.0] - 2026-11-17

### Added
- Growth and upload tooling, all driven by data files: `videoengine.hooks` (batch thumbnails, contact sheets),
  `videoengine.ab_thumbs` (A/B variants and comparison sheet), `videoengine.growth` (title checks with a rollback
  log, CTR two-proportion z-test, pinned comments), `videoengine.batch_shorts` (Short scripts from one JSON spec),
  `videoengine.upload_prep` (upload folder with per-Short metadata) and `videoengine.lessons` (Markdown lesson pages).
- `videoengine.config` and `channel.example.json`: playlist links, video ids and the episode map live in a
  git-ignored `channel.json`, never in code.
- Sample inputs: `examples/lessons/arch_evolution.py`, five Short scripts in `examples/shorts/`, and example CSV/JSON
  files for every tool.
- `docs/growth-tooling.md` and `tests/test_growth_tools.py`.

### Changed
- The Short-to-episode link is a data-driven lookup with a fallback, instead of a fixed map that only knew the
  first fifteen Shorts.

## [1.2.0] - 2026-11-15

### Added
- `docs/how-it-works.md`: a step-by-step walkthrough of both engines, with key concepts.

### Changed
- Docs: training-grade README and walkthrough. Added what problem this solves, what you will learn, key concepts,
  a mermaid diagram, the Shorts `--check` command, output locations, and an accurate repo layout.

### Fixed
- The Shorts engine did not run the banned-word check, although the README said every build does. `shorts.validate`
  now applies it, with a test.

## [1.1.0] - 2026-11-15

### Added
- `CHANGELOG.md`, `CONTRIBUTING.md` and a documentation index in `docs/README.md`.

## [1.0.0] - 2026-11-14

### Added
- First public release: the maintained code, documentation, tests and CI.
