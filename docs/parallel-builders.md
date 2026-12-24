# Parallel builders: briefs, staging, an independent audit and gates

Making one video at a time is safe and slow. Making ten at once, with several builders (people or agents) working
side by side, is where a pipeline loses work: two builders edit the same renderer, one sorts the upload queue
while another appends to it, a half-finished file is swapped into the upload folder, an unreviewed video goes
out. This guide is the set of rules that let several builders run at once without those failures, and the three
small tools that enforce the mechanical parts:

| Tool | Rule it enforces |
|---|---|
| `videoengine.shared_files` | shared files are append-only; a queue edit changes only one row's date and time; LF kept; backup first |
| `videoengine.fixes_json` | review fixes are data, applied only when the old text occurs exactly once; the file keeps its format |
| `videoengine.hashtag_gate` | nothing is uploaded without a full hashtag line and a full tag list |

Everything else here is process: who may write what, and in which order.

## The roles

- **Coordinator.** Writes the briefs, hands out prefixes, owns the shared files (the queue, the shared library
  code), applies audit fixes and markers, and does the swap. One coordinator, so one writer for shared state.
- **Builders.** Each builds one item (say, one EN + HI pair of Shorts) from a brief and stops at STAGED. A builder
  never uploads, never swaps and never edits another builder's files.
- **Auditor.** Independent and read-only. Its only write is its own audit file. It checks every claim again
  instead of trusting the builder's report, and gives a verdict.
- **Upload run.** Uploads only items that have a PUBLISH-OK marker and pass the gate, in queue order.

## Rule 1: one prefix per builder

Every builder gets a short prefix (`b3_`, `hail_`, the item code) in its brief, and every file it creates
carries it: scene scripts, staging folders, scratch frames, logs. Two builders can then never write the same
path, and a reviewer can tell at a glance whose file a file is.

- **Fork, don't edit.** To reuse a sibling's chain (its scene script, its layout), copy the files under your own
  prefix and change the copies. The original chain may still be rendering or under audit.
- **Shared library files are read-only for builders.** The renderer, the Shorts standard, shared text sources:
  only the coordinator changes them, and says so in the brief ("updated today; just use it").
- **Your own processes only.** Render one job at a time and stop only processes you started.

## Rule 2: shared files are append-only

Some files every builder touches: a build log, a notes file, the upload queue. For those:

- New lines go at the end. Nothing above is rewritten, reordered or sorted.
- A queue edit changes only the date and time at the start of one row, found by its item. The row keeps its
  place in the file, and every other byte stays the same, so the diff is one line.
- LF line endings are kept. A file with CRLF, or a new line that contains a line break, is refused, not converted.
- Before the first write, the file is copied to `<name>.before_<tag>`. An existing backup is never overwritten, so
  the oldest copy survives a second run.

```bash
python -m videoengine.shared_files retime output/pb/queue.csv tip_07_en "2026-01-06 12:30" --tag move0106
# tip_07_en: 2026-01-06 11:00 -> 2026-01-06 12:30 (backup queue.csv.before_move0106)
python -m videoengine.shared_files append output/pb/queue.csv "2026-01-06 19:30,tip_07_hi,hi,general," --tag add07
# appended 1 line(s) to queue.csv (backup queue.csv.before_add07)
```

`retime` refuses an item that is on no row or on more than one, a malformed time, the time the row already has,
and a time another row already uses. Nothing is written when it refuses.

`daily_cap --write` rewrites and sorts the whole queue. That is fine as a coordinator step when no builder is
writing, and wrong while builders are. During a parallel run, use `shared_files`.

## Rule 3: builders stop at STAGED

A builder's output goes to its own staging folder, never into the folder the upload run reads:

```
_staging_<prefix>_<code>/
    <code>_en.mp4  <code>_en.srt  <code>_en_cover.jpg
    <code>_hi.mp4  <code>_hi.srt  <code>_hi_cover.jpg
    jobs.json      metadata, with audit_marker "PENDING-AUDIT" and no publish time
    STAGED.md      what was made, and the evidence for the auditor
```

`STAGED.md` lists, per language: the duration, the MD5 of every file, the loudness, the result of each check in
the brief (edge scans with frame counts, the burned-in token check, a full decode with 0 errors), the source line
each fact comes from, and anything left out and why. It is a claim, not a proof: the auditor checks it again.

## Rule 4: an independent, read-only audit

The auditor reads the brief the builder followed, the staging folder and the sources, and writes one file. It
never edits the staging folder, the queue or anything else. Its verdict is one of:

- **PUBLISH-OK.** Ship as is. The audit gives one marker string per language, naming the MD5 of the file it
  passed.
- **FIX-THEN-PUBLISH.** Text fixes only (metadata: description, pin, tags). The fixes are a JSON block in the
  audit, and the marker strings are given for after they are applied.
- **NOT-OK.** Something in the audio or picture is wrong. Exact fixes go back to the builder for a re-render; no
  marker for that language.

Text fixes are data, never prose to retype:

```json
{"fixes": [
  {"id": "tip_07_hi", "field": "description", "old": "साफ़ करो, वहाँ", "new": "साफ़ करें, वहाँ", "why": "polite form"},
  {"id": "tip_07_en", "field": "tags", "old": "phone storage", "new": "", "why": "same search as 'phone storage full'"}
]}
```

## Rule 5: fixes, then markers, then the swap

The coordinator applies an audit in this order, so a half-applied state is never live:

1. **Apply the text fixes** with `fixes_json`. Each `old` must occur exactly once; one failed fix and that file is
   not written. `id`, `file`, `captions`, `cover` and `audit_marker` are protected fields: a text fix cannot
   change them. `--protect` adds fields to that list; nothing removes one.
2. **Run the gate** (`hashtag_gate`) on the fixed metadata.
3. **Set the marker** (`audit_marker`) from the audit, and check the MD5 it names against the staged file. A
   different MD5 means the file changed after the audit: stop.
4. **Swap.** Move the current files out of the upload folder into an originals folder (never delete them), copy
   the staged files in, and append one line to the item's notes: what was swapped, from where, which audit
   passed it, and where the originals are.

Keeping the originals makes every swap reversible: if a problem shows up later, swapping back is a copy.

## The re-cut lane

A pre-air review sometimes finds a problem that text cannot fix, in items that are already built and queued: the
audio uses an old call to action, or a form of address the house style no longer uses. Those go to a re-cut
lane with its own short brief:

- **Narrow scope.** Say exactly what changes (one language; the verb forms and the end line) and what must not:
  facts word for word, qualifiers and dates intact, titles and tags untouched.
- **Same pattern as a build.** Own prefix copies, own staging folder (`_recut_staging_<tag>_<code>`), stop at
  STAGED, independent audit, then the swap with originals kept.
- **Priority by air date,** in a table in the brief: code, air time, status. The coordinator updates the status
  column (STAGED, PUBLISH-OK, SWAPPED with the time).
- **An upload hold.** The upload run must not upload a listed item until its re-cut is swapped in or the
  coordinator releases it.
- **A fallback.** If a re-cut is not PUBLISH-OK by the upload run before its air time, the original uploads
  unchanged. It was already audited, so it is not wrong, only less polished. The upload run logs "fallback".
- **Items with no time left** are named in the brief as uploading as they are, so nobody re-cuts them in a rush.

## Pre-air review: fixes as JSON

Before a window of uploads (say, everything airing in the next two weeks), a reviewer reads each item's metadata
against the current rules and writes a review file. Every text problem becomes a fix in a ```` ```json ```` block,
one block per item or one for all; problems that need a re-render go to the re-cut lane instead. The coordinator
runs `fixes_json` straight on the review file:

```bash
python -m videoengine.fixes_json videos/ growth/preair_review.md               # dry run: what would change
python -m videoengine.fixes_json videos/ growth/preair_review.md --write --tag preair0105
```

A fix that was already applied fails instead of applying twice: either its `old` text is gone, or, when `new`
contains `old` (hashtags added before `#Shorts`, words added around a phrase), its `new` text is already in the
field and the fix fails as "already applied". Matches are counted overlapping, so `aa` in `aaa` is two and fails.
A replacement that would leave `old` in the result (`aab` with `ab` -> `b` gives `ab`) fails as not idempotent.
Running the same review again is safe.

## The gate before upload

The last step before an upload is `hashtag_gate`. With the defaults it wants the description to end in a line of
20-30 hashtags (each 3-26 characters after the `#`, letters, marks, digits and `_` only, plus the zero-width
joiner and non-joiner that Indic scripts use, with at least one letter or digit, no duplicates, no banned word,
ending `#Shorts`) and 16-25 tags within Studio's 500-character count. Every limit is data
(`examples/parallel_builders/gate.example.json`). The upload run stops on exit code 1.

## Worked example

The files are in `examples/parallel_builders/`: one fictional item, `tip_07`, as a builder staged it (EN + HI
metadata in `videos/tip_07/jobs.json`), the auditor's review (`review.example.md`, verdict FIX-THEN-PUBLISH) and the
gate settings. Work on a copy:

```bash
mkdir -p output/pb && cp -r examples/parallel_builders/videos output/pb/ && cp examples/upload_queue.example.csv output/pb/queue.csv
```

**1. The gate catches the short hashtag line** the builder left on the HI description:

```bash
python -m videoengine.hashtag_gate output/pb/videos --config examples/parallel_builders/gate.example.json
# OK    tip_07_en
# FAIL  tip_07_hi
#         3 hashtags (need 20-30)
# 2 jobs: 1 pass, 1 fail
```

**2. Dry-run the audit's fixes,** then write them:

```bash
python -m videoengine.fixes_json output/pb/videos examples/parallel_builders/review.example.md
# ok    tip_07/jobs.json  tip_07_hi.description  'पहले downloads folder साफ़ करो, वहाँ' -> 'पहले downloads folder साफ़ करें, वहाँ'
# ok    tip_07/jobs.json  tip_07_hi.description  '#PhoneStorage #फ़ोनटिप्स #Shorts' -> '#PhoneStorage #फ़ोनटिप्स #StorageFull #P'
# ok    tip_07/jobs.json  tip_07_en.tags  'phone storage' -> ''
# 3 fixes: 3 apply, 0 fail; 0 files written (dry run)
python -m videoengine.fixes_json output/pb/videos examples/parallel_builders/review.example.md --write --tag audit0105
# ...
# written tip_07/jobs.json (backup jobs.json.before_audit0105)
# 3 fixes: 3 apply, 0 fail; 1 file written (written)
```

`diff output/pb/videos/tip_07/jobs.json.before_audit0105 output/pb/videos/tip_07/jobs.json` shows only the
changed lines: the removed tag (and the comma on the line before it) and the one description line. The indent,
key order and Devanagari text are as the builder wrote them.

**3. The gate passes,** and running the same fixes again fails safely:

```bash
python -m videoengine.hashtag_gate output/pb/videos --config examples/parallel_builders/gate.example.json
# 2 jobs: 2 pass, 0 fail
python -m videoengine.fixes_json output/pb/videos examples/parallel_builders/review.example.md
# FAIL  tip_07/jobs.json  tip_07_hi.description  old text found 0 times (need exactly 1)
# ...
# 3 fixes: 0 apply, 3 fail; 0 files written (dry run)
```

**4. Markers and the swap** (step 3 and 4 of rule 5) are the coordinator's, with the MD5 check against the
audit's marker strings.

**5. The queue:** the EN slot moves and the HI row is appended, with the two commands in rule 2. `diff` against
the first backup shows one row with a new time, in its old place, and one row added at the end.

## Checklists

**Brief (coordinator)**

- [ ] Inputs: the topic and the source to re-check today; "if you cannot read the source, stop and report".
- [ ] The builder's prefix, the sibling chain to fork, and which shared files were just updated.
- [ ] Content rules and lengths, the end line, the metadata rules (title, tags, hashtags, pin).
- [ ] The checks to run before reporting, and what `STAGED.md` must contain.
- [ ] What the builder must never touch: the queue, other chains, shared library files, uploads.

**Builder**

- [ ] Every new file carries my prefix; I forked, I did not edit a sibling's files.
- [ ] Rendered one job at a time; stopped only my own processes.
- [ ] Every check in the brief run, results in `STAGED.md` with MD5s.
- [ ] `audit_marker` is `PENDING-AUDIT`; no publish time; nothing swapped, queued or uploaded.

**Auditor**

- [ ] Wrote only my audit file.
- [ ] Re-checked the sources and every claim myself; re-ran the checks.
- [ ] Verdict, fixes as JSON (each `old` copied exactly from the file), marker strings with the MD5s I passed.

**Coordinator, after the audit**

- [ ] `fixes_json` dry run, then `--write --tag <tag>`; every fix applied.
- [ ] `hashtag_gate` passes.
- [ ] Marker set; its MD5 matches the staged file.
- [ ] Swap: originals moved to the originals folder, staged files copied in, one line appended to the notes.
- [ ] Queue: `shared_files retime` / `append` only, each with its own tag.

**Upload run**

- [ ] PUBLISH-OK marker present; item not on a hold list (or its re-cut is swapped in, or "fallback" logged).
- [ ] `hashtag_gate` passes for the item.

## Limits

- The tools check structure, not truth. Facts, tone and whether a fix is right are the auditor's job.
- `shared_files` is not a lock. It keeps each edit small and refuses unsafe ones, but two writers at the same
  moment can still race; that is why the coordinator is the one writer for shared state.
- `retime` checks that a time is a real date and time (`2026-13-45 99:99` is refused), not only its shape.
- `retime` treats a time as taken when any row uses it, whatever its language. Queues that share slot times across
  languages need their own rule.
- `fixes_json` refuses files whose layout it would change (for example, lists on one line). `--allow-reformat`
  writes them anyway; the first diff is then larger.
