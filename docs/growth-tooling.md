# Growth tooling

The engines turn scripts into videos. These tools handle what comes after: testing thumbnails and titles, writing
pinned comments, preparing Shorts for upload, and publishing lesson pages. Every tool reads a data file and writes
files. None of them calls the YouTube API or uploads anything; publishing stays a human step.

## The channel config

Everything specific to one channel lives in a JSON file, never in code:

```bash
cp channel.example.json channel.json     # git-ignored
```

The tools look for `--config`, then `VE_CONFIG`, then `./channel.json`. `VE_SERIES`, `VE_REPO_URL`,
`VE_MAIN_PLAYLIST_URL` and `VE_SHORTS_PLAYLIST_URL` override the file.

| Key | Meaning |
|---|---|
| `series`, `repo_url` | Shown in metadata and lesson pages |
| `main_playlist_url`, `shorts_playlist_url` | Playlist links added to descriptions and the lesson index |
| `episodes` | Episode id -> `video_id`, `label`, `code` folder, optional quick-check `question` |
| `shorts` | Short id -> `{"episode": "<episode id>"}` or `{"video_id", "label"}`; add `title` + `short_id` to list it in the lesson index |
| `default_related` | The video a Short links to when nothing else matches |
| `pinned_comment.template` | Template with `{question}`, `{code_url}`, `{notes_url}`, `{next_url}` |

## Thumbnails: batch, then A/B

`videoengine.hooks` renders one thumbnail per row of a CSV (`id,hook,highlight,visual,tag`) and contact sheets of
twelve, so a whole series can be reviewed at a glance. Each hook is checked first: the highlight word must be in
the hook, at most three lines, at most six words, and a known visual.

`videoengine.ab_thumbs` renders challenger variants for selected videos and puts them on one sheet, next to the
live thumbnail when you give its path. Run the test (YouTube's built-in thumbnail test, or a manual swap for a fixed
window), then score it:

```bash
python -m videoengine.growth ab --a 4000 120 --b 4100 165
# CTR A 3.00%  B 4.02%  lift +34.1%  z 2.50  p 0.0124  -> B
```

The verdict is `not enough data` below 1,000 impressions per arm (change it with `--min-impressions`), and
`no difference` when p is 0.05 or more. A two-proportion z-test assumes the two arms saw similar traffic; a
manual swap over two different weeks does not guarantee that, so treat a borderline result as a tie.

## Title experiments

`growth titles` reads a CSV of `video_id,old_title,new_title,keyword,start_date` and:

- checks each new title: not empty, at most 100 characters, no `<` or `>`, not all caps, no banned word
  (from `banned_words.txt`);
- reports whether the keyword sits in the first ~60 characters, the part a phone shows;
- writes `title_changes.md` with the old title kept for rollback and a review date 14 days after the start.

Change one thing at a time. If you change a title and a thumbnail on the same day, the CTR change cannot be
attributed to either.

## Pinned comments

`growth pinned` writes one comment per episode, in config order: the quick-check question, the code folder, the
lesson notes page and the next episode (the playlist for the last one). A line whose fields are missing is dropped,
so an episode without a question gets no empty "Quick check" line. Output: `pinned_comments.json` and
`pinned_comments_paste.txt` for copy-paste.

## Shorts in batches

`videoengine.batch_shorts` writes many Short scripts from one JSON spec (see
`examples/shorts_batch.example.json`). Shared fields go in `defaults`. The spec is validated before anything is
written: unique ids, titles of 100 characters or less, every beat as `[headline, say, visual]`, and the cover
highlight inside the hook. Existing scripts are not overwritten without `--force`, so hand edits are safe.
`--covers DIR` also renders a vertical cover per Short.

## Upload prep

`videoengine.upload_prep` copies each rendered Short (`video.mp4`, `captions.srt`) to `upload/shorts/` and writes a
`.txt` with the title, the description (body, full-episode link, playlist link, hashtags plus `#Shorts`), tags and
a `RELATED_VIDEO` line.

Which long video a Short links to is looked up, in order:

1. `META["related_video"]` in the Short script;
2. the config `shorts` map by exact id, then by number prefix (`s07` matches `s07_mcp`, so renaming a Short does
   not break the link);
3. `META["source_episode"]` when it is an episode id in the config;
4. `default_related`;
5. nothing: the Short is still prepared, without an episode link, and the run says so.

A Short whose title is over 100 characters or whose description contains `<` or `>` is skipped and the command
exits non-zero.

## Lesson pages

`videoengine.lessons` turns lesson scripts into one Markdown page each, plus an index: video link, clickable
chapters (from `output/<id>/youtube.txt` when the lesson has been built), the slide content and the full narration,
and previous/next links. A lesson with no `video_id` in the config gets a page without the watch link. Every page is
checked against `banned_words.txt` before it is written.

## Shorts standard: hook, call to action, tags

`videoengine.shorts_standard` holds the checks every new Short goes through before upload:

- **Hook first.** The first spoken line is the hook, at most `hook_max_words` words for its language (9 for
  English by default). Use a warning or a "do this" hook ("Never paste these 3 things", "Lost your
  marksheet?"). `check_hook` rejects "X vs Y" and "X versus Y" hooks: those were swiped away hardest in our own
  retention numbers.
- **One call to action, two places.** `with_spoken_cta` adds the spoken line once at the end of the close line;
  `with_desc_cta` puts the description line once, just above the hashtag paragraph.
- **About sentence.** `with_about` adds one natural sentence carrying the broad keywords of a group, above the call
  to action and hashtags. Never a bare keyword list.
- **Tags.** `build_tags` puts the best `specific_first` phrases first, then the broad words of the chosen groups
  and `general`, then the remaining specific phrases, deduped without regard to case, until the cap.
  `check_tags` flags too few tags, duplicates, empty tags and anything over the cap.

The cap is YouTube Studio's 500-character tag limit, counted the way Studio counts it (measured in Studio):
characters of every tag, plus 1 per comma between tags, plus 2 for each tag that contains a space, because Studio
wraps it in quotes. So `["phone tips", "gk"]` costs 10 + 2 + 1 + 2 = 15. `tag_cost` does this sum.

All text is data. The defaults are generic and English-only; copy `examples/shorts_standard.example.json` and
pass it as `--config` or `VE_SHORTS_STANDARD`. `languages`, `broad` and `about` merge one level deep over the
defaults.

| Key | Meaning |
|---|---|
| `tag_cap`, `min_tags`, `specific_first` | Studio limit (500), minimum tag count (16), specific phrases before broad words (8) |
| `languages.<lang>` | `hook_max_words`, `spoken_cta`, `desc_cta` |
| `broad.<group>` | Broad keywords for a topic group; `general` is always added last |
| `about.<group>.<lang>` | The one about sentence for that group and language |

```bash
python -m videoengine.shorts_standard hook "MCP vs function calling"      # exits 1 and says why
python -m videoengine.shorts_standard --config examples/shorts_standard.example.json \
    tags "upi fraud,upi scam" --group scam                                # tags + Studio char count
```

With only two specific phrases the example prints 13 tags and a warning that 16 are needed: give more specific
phrases or add broad words to the config.

## Daily cap for the upload queue

`videoengine.daily_cap` keeps a queue to at most N new uploads per language per day. The queue is a CSV with the
header `when,item,lang,class,note` (`examples/upload_queue.example.csv`):

- From `--start` on, each day and language keeps its best `--cap` rows: priority class first (`--order`, best
  first; unknown classes last), then the earliest original date, then queue order. The rest carry to the next day
  with room.
- A row that stays on its own day keeps its time. A moved row, or one whose time is already taken, gets the first
  free time in the language's `--slots` list.
- Class `fixed` (for example, setting an old video private at a set time) is not an upload: it never moves and does
  not count or block a slot time. Rows before `--start` and rows in a language with no cap are never touched.

```bash
python -m videoengine.daily_cap examples/upload_queue.example.csv --start 2026-01-05 --cap en=2 --cap hi=2 --slots en=09:30,11:00,12:30 --slots hi=18:30,19:30,20:30 --order news,trend,general,swap
# 2026-01-05 en 2 ... 5 moved
#    tip_01_en  2026-01-05 09:30 -> 2026-01-06 09:30
```

It is a dry run unless you add `--write`, which rewrites the file sorted by time. Running it again moves nothing.

## SEO update for scheduled videos

Before a scheduled video goes public you may want to sharpen its title, description or tags. `videoengine.seo_update`
shows exactly what such a pass would change, without changing anything. It reads every `jobs.json` under a
folder (a list of jobs, or `{"jobs": [...]}`; each job needs an `id`) and a file of proposed changes, and writes a
metadata-only diff: per video and field, the old and the new value, plus the checks the new value fails.

- **Changes file.** JSON keyed by id (`{"<id>": {"title", "description", "tags", "keyword"}}`) or a list of objects
  with an `id`; or a CSV with the header `id,title,description,tags,keyword` and comma-separated tags in the cell.
  A missing field, a JSON `null` or an empty CSV cell means "no change". Any other field or column (a typo
  such as `tittle`, or `Title` in capitals) is an error, so a proposed change cannot vanish silently.
- **Normalising.** Titles and tags are trimmed and empty tags dropped; Windows line endings in descriptions become
  `\n` and outer whitespace is trimmed. A field that is equal after that is left out, and so is a video with no
  changed field. Tag entries also list what was `added` and `removed`.
- **Checks on new values.** Titles use the same rules as `growth titles` (not empty, at most 100 characters, no
  `<` or `>`, not all caps, no banned word). A `keyword` must sit in the first 60 characters of the new title;
  `--require-keyword` makes one mandatory. `--no-question-titles` flags a title that is only a question (hashtags
  aside). Descriptions: at most 5000 characters, no `<` or `>`. Tags: at most 500 characters as Studio counts them
  (`shorts_standard.tag_cost`), no duplicates, no comma inside a tag (Studio would split it), and a change that
  removes every tag is flagged; `--min-tags N` adds a minimum.

It only reads `jobs.json` files. It never opens a video file, never rewrites `jobs.json` and makes no API call:
you apply the reviewed changes in YouTube Studio yourself.

```bash
python -m videoengine.seo_update examples/seo_update/videos examples/seo_update/changes.example.json
python -m videoengine.seo_update examples/seo_update/videos examples/seo_update/changes.example.csv \
    --no-question-titles --out output/seo_diff.json
# 2 videos, 3 fields changed, 0 unchanged, 0 unknown ids, 0 issues -> output/seo_diff.json
```

The exit code is 1 when any check fails or a change names an id that is not in the folder, so it can gate a script.
It is 2, with a one-line `error:` message, on bad input (an unreadable or malformed file, an unknown field, a CSV
without an `id` column) and when `--out` would overwrite an input: any `jobs.json`, the changes file, or a path
inside the jobs folder.

## Trend sweep

A timely video only helps if it airs before its date, and it only earns trust if its facts come from an official
source. The daily sweep checks a fixed list of official sources, writes each candidate topic into a research table,
checks whether a made video already covers it, and decides. `videoengine.trend_sweep` does the mechanical half from
data files, so every decision comes with the same scored, written-down reasons. The human half (opening the sources,
reading the notice, typing the phrase into the search box) follows [trend-sweep-template.md](trend-sweep-template.md),
which also lists the rules.

- **Candidates.** CSV or JSON, one row per topic: `id` (optional), `topic`, `event_date` and `deadline`
  (`YYYY-MM-DD`), `source_url`, `search_suggest` (yes/no), `audience_fit` (0-3), `advice` (yes/no) and `notes`. Any
  other field is an error.
- **Config.** `official_domains` (required), the `weights`, `unofficial_cap`, `build_min`, `move_min`,
  `duplicate_threshold` and optional `stopwords` (a list of strings), merged over the defaults
  ([`config.example.json`](../examples/trend_sweep/config.example.json)). Every number must be finite (no `NaN`
  or `Infinity`), weights and urgency points must be 0 or more, and the urgency table cannot be empty. An official
  domain is a bare host with at least two labels: `gov` on its own, an IP address, a scheme, a path, a port or a
  wildcard is an error.
- **Stock.** `--titles` text files (one title per line, or `id<TAB>title`) and `--jobs` folders of `jobs.json`, both
  repeatable. Give every series: a topic counts as new only if no title in any of them covers it. Without any stock
  the table says "duplicates NOT checked" and a warning goes to stderr.
- **Official-source rule.** The host of `source_url` must equal an allowed domain or end in `.` plus one. Hosts are
  lowercased and IDNA-encoded (so full-width dots count as `.`), then the port and one trailing dot are dropped.
  `news.example.gov` and `example.gov.` match `example.gov`; `evil-example.gov`, `example.gov.attacker.example` and
  `example.gov..` do not. A URL with a user part (`https://example.gov@attacker.example/`), a backslash or
  whitespace, or without `http://`/`https://`, is rejected outright: it never counts as official.
- **Score.** One column per part, so the total can be checked by eye:

  | Part | Default |
  |---|---|
  | Urgency, days to the nearest upcoming `event_date` or `deadline` | 0-1: 35, 2-3: 30, 4-7: 20, 8-14: 10, 15-30: 5, later or no date: 0 |
  | Official source | 15 |
  | Search suggestion | 20 |
  | Audience fit | 10 per point (0-3) |
  | Cap without an official source | 40 (must be below `build_min` and `move_min`) |
  | Duplicate of the stock | -50, floored at 0 |

- **Duplicate.** Titles become tokens (case-folded, punctuation and stopwords such as "how", "the" and "shorts"
  dropped, a plural `s` trimmed; Devanagari words stay whole). Similarity is the shared tokens over the tokens in
  the shorter title, with at least two shared when both have two or more. A one-word title or topic needs only that
  one word shared, so a stock title such as "Weather" matches every topic with "weather" in it; give stock items
  real titles. At or above `duplicate_threshold` (0.6) the best match is reported with its id, file and similarity.
- **Decision**, first rule that applies: an `advice` topic is SKIP; every date passed is SKIP; a duplicate is MOVE
  (pull the made video forward, do not rebuild) when its score before the penalty reaches `move_min` (50), else
  SKIP; otherwise BUILD at or above `build_min` (60), else SKIP. Rows are listed BUILD, then MOVE, then SKIP, each
  highest score first.
- **Timely check** (`--queue`, the `daily_cap` CSV). A queued item from `--today` on is flagged when it airs after
  its event. The event date comes from `event=YYYY-MM-DD` in the row's note, else from the candidates whose stock
  match has the item's id: their `event_date`, or their `deadline` when the event date is empty, and the earliest
  one when several candidates match the same item.
- **Output.** The Date column shows the date the days were counted to: the nearest upcoming one of `event_date` and
  `deadline`, or the latest one when both have passed (CSV: `date_used`). In CSV output, a text cell that starts
  with `=`, `+`, `-`, `@`, a tab or a carriage return gets a leading `'`, so a spreadsheet opens it as text and not
  as a formula; the numeric columns are written as numbers.

```bash
python -m videoengine.trend_sweep examples/trend_sweep/candidates.example.csv \
    --config examples/trend_sweep/config.example.json --titles examples/trend_sweep/stock_titles.example.txt \
    --queue examples/trend_sweep/queue.example.csv --today 2026-01-05 --out output/sweep.md
# 7 candidates: 1 BUILD, 1 MOVE, 5 SKIP; 2 timely flags -> output/sweep.md
```

On the fictional example, `c2` (an official notice three days out, no stock) is BUILD with 85. `c1` scores 95
but `tip_06_en` already covers it, so it is MOVE, and the timely check flags `tip_06_en`, queued two days after the
event. `c3` (a news site, raw 85) is capped at 40 and `c4` uses a look-alike host, so both are SKIP; so are the
advice topic, the past date and the low-scoring evergreen topic. `--format csv` or `--format json` gives the same
table for a spreadsheet or a script.

It reads files only: it never changes the queue, a `jobs.json` or a video, and makes no network call. The exit code
is 1 when the timely check flags a queued item, and 2, with a one-line `error:` message, on bad input (an unreadable
file, an unknown field, a bad date or config) or when `--out` would overwrite an input: a candidates, config,
titles or queue file, any `jobs.json`, or a path inside a `--jobs` folder.

## Weekly analytics review

Once a week the numbers should decide what to make next. Read by eye, a table of thirty videos invites a story about
the one that did well. `videoengine.weekly_review` writes the same review every week from one CSV export, with the
rules written down and every thin number marked. The routine around it (what to export, how to read the review,
what to change) is in [weekly-review-template.md](weekly-review-template.md).

- **Input.** One CSV, one row per video. Headers are matched case-insensitively, ignoring spaces, brackets and `%`,
  so Studio-style names work: `Video title`, `Stayed to watch (%)`, `Average percentage viewed (%)`,
  `Subscribers gained`, `Video publish time`. `title` and `series` are required; `language`, `published`, `slot`,
  `views`, `engaged_views`, `stayed_pct`, `avg_pct_viewed`, `subs_gained` and `traffic_source` are optional. Other
  columns are ignored and listed under Notes. Two headers that mean the same field are an error. A row titled
  `Total` is skipped.
- **Missing values.** An empty cell, `n/a`, `na`, `-`, `--`, an en or em dash, `none` or `null`. A missing value is
  left out of every median and total that uses it and is never read as 0; the review counts them at the top.
  Numbers may carry thousands commas and a trailing `%`. Stayed % must be 0-100; views cannot be negative;
  average % viewed can pass 100 (looping viewers); subscribers can be negative (net).
- **Published.** `YYYY-MM-DD`, with an optional ` HH:MM` or `THH:MM` (seconds allowed), or `Jan 5, 2026` / `5 Jan
  2026`. It gives the weekday. The slot is the `slot` column when given, else the hour of the published time
  (`09:30` falls in `09:00`). `--from` and `--to` keep videos published in that range (both inclusive).
- **Definitions.**

  | Measure | Definition |
  |---|---|
  | Stayed % | of the people shown the Short in the feed, the share who stayed to watch (the export column) |
  | Swipe % | 100 - stayed %, the share who swiped away; only where stayed % is given, never estimated from engaged views |
  | Avg % viewed | average share of the video's length watched (the export column) |
  | Subs per 1k views | total subscribers gained / total views x 1000, over videos with both numbers |
  | Median | the middle value (the mean of the middle two for an even count) over videos with that number |

- **Small samples.** Every median, total and rate built from fewer than `--min-n` videos (default 8) is marked `*`,
  and each group with such a number is listed under "Small-sample warnings" with the count per measure: direction
  only, not proof. Eight is a floor for reading a direction, not a significance test.
- **Keep / try / drop**, per series, against all videos in the review:

  | Decision | Rule |
  |---|---|
  | KEEP | median stayed % at or above all videos' median, and subs per 1k views at or above all videos' |
  | DROP | median stayed % at least `--drop-gap` points (default 10) below, and subs per 1k views below half of all videos', with `--min-n` or more videos |
  | TRY | everything else: mixed signals, missing data, or a DROP with fewer than `--min-n` videos |

  A KEEP with fewer than `--min-n` videos is written "KEEP (direction only)". The review also names the weekday and
  the slot with the highest median stayed %, marked direction only when it rests on fewer than `--min-n` videos.

```bash
python -m videoengine.weekly_review examples/weekly_review/metrics.example.csv --week "5-11 Jan 2026" \
    --out output/weekly_review.md
# 27 videos, 3 series: KEEP 2, TRY 0, DROP 1; 10 small-sample warnings -> output/weekly_review.md
```

On the fictional example, "Quick facts" (12 videos) is KEEP: median stayed 64.4% against 60.9% for all videos and
1.52 subscribers per 1,000 views against 1.21. "Money basics" (10 videos) is DROP: 10.4 points below on stayed %
and 0.55 subscribers per 1,000 views. "Office humour" looks best on both measures but has 5 videos, so it is "KEEP
(direction only)", and every weekday (2-5 videos each) is marked `*`. `--format json` gives the same numbers for a
script.

It reads one file and makes no network call. The exit code is 2, with a one-line `error:` message, on bad input (an
unreadable file, a missing required column, two columns with one meaning, a bad number or date, bad `--from`,
`--to` or `--min-n`) or when `--out` is the input file.

## Review fixes, shared files and the upload gate

When several builders work at once, three tools enforce the mechanical rules: `fixes_json` applies an audit's or
a pre-air review's text fixes (each `old` must occur exactly once, the file keeps its format, a backup is made
first), `shared_files` keeps the queue and logs append-only (a queue edit changes one row's time and nothing
else), and `hashtag_gate` checks every job's hashtag line and tags before upload. The rules they belong to, a
worked example on `examples/parallel_builders/` and checklists are in [parallel-builders.md](parallel-builders.md).

## Sample inputs

- `examples/lessons/arch_evolution.py`: a full ten-minute lesson on how AI assistant architecture evolves.
- `examples/shorts/s48`-`s52`: five Shorts cut from that lesson.
- `examples/*.example.csv` / `*.example.json`: one input file for each tool above.
- `examples/seo_update/` and `examples/trend_sweep/`: the inputs for the SEO update and the trend sweep.
- `examples/parallel_builders/`: one fictional staged item (`videos/tip_07/jobs.json`), an audit with fixes as
  JSON (`review.example.md`) and the gate settings (`gate.example.json`).
- `examples/weekly_review/metrics.example.csv`: 27 made-up videos in three series, with Studio-style headers, a
  `Total` row and a few missing values, for the weekly review.

## Tests

`tests/test_growth_tools.py` covers the pure functions: config precedence, every step of the Short-to-episode
lookup, description building and checks, spec validation and generated script source, hook checks, title checks,
the CTR test verdicts, pinned-comment templating and lesson page building. `tests/test_shorts_standard.py` covers
the Shorts standard: config merge, hook rules, call-to-action and about placement, the Studio tag count and the
tag builder. `tests/test_daily_cap.py` covers the cap, priority,
carry-over, slot rules and the CLI. `tests/test_seo_update.py` covers the SEO diff: JSON and CSV
changes, unchanged fields left out, CRLF, Devanagari titles, missing fields, every check and the CLI.
`tests/test_trend_sweep.py` covers the trend sweep: official-domain matching with look-alike hosts, IDN, ports and
missing schemes, urgency steps, duplicate detection, the score breakdown and cap, every decision rule, the timely
check, the output formats and the CLI. `tests/test_weekly_review.py` covers the weekly review: header aliases,
missing values, number and date parsing, medians, subscribers per 1,000 views, grouping, the small-sample warning,
each keep / try / drop rule, the Markdown output and the CLI. `tests/test_fixes_json.py`, `tests/test_hashtag_gate.py`
and `tests/test_shared_files.py` cover the exact-once fix rules, format keeping (indent, BOM, CRLF, escapes), backups,
the hashtag and tag rules, append-only and time-only edits and the three CLIs. No rendering, no network.
