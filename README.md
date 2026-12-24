# script-to-video-engine

[![CI](https://github.com/Avinash186200/script-to-video-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/Avinash186200/script-to-video-engine/actions/workflows/ci.yml) ![Python](https://img.shields.io/badge/python-3.11-blue) [![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Write a lesson as a short Python script. Get back a narrated 1080p video with captions and YouTube chapters, a
vertical Short with word-by-word karaoke captions, and matching thumbnails.

I built this to produce a 50-episode AI engineering course and its Shorts on my own, without recording or editing
anything by hand: [AI Engineering from Scratch](https://github.com/Avinash186200/ai-engineering-from-scratch)
([YouTube playlist](https://www.youtube.com/playlist?list=PLKRdiVI5CiMg)). Every video on that channel came out of
these engines.

| Slide lesson (16:9) | Short (9:16) | Short cover | Thumbnail |
|---|---|---|---|
| ![lesson](docs/lesson_frame.jpg) | ![short](docs/short_frame.jpg) | ![cover](docs/cover.jpg) | ![thumbnail](docs/thumbnail.jpg) |

## What problem this solves

Making a teaching video by hand means recording narration, building slides, editing, timing captions and writing
chapters, every time. For a 50-episode course that is weeks of editing. This repo turns a lesson written as plain
Python data into a finished, narrated video with captions and chapters, so changing a lesson means editing text and
rebuilding.

## What you will learn

- How to describe a video as data (a list of narrated steps) and render it with code.
- How to drive a text-to-speech service from Python, including word-level timing.
- How to draw slides and simple animations with Pillow.
- How to use ffmpeg to encode segments and join them without re-encoding.
- How to derive captions and YouTube chapters from measured audio lengths, so they never drift.
- How a fast "check mode" and a banned-word list make a content pipeline safe to run often.

## Key concepts

- **Text-to-speech (TTS):** turns text into spoken audio. Here: edge-tts, a free online service.
- **Word-boundary event:** the TTS service reports when each word starts. Shorts use it to highlight words in time.
- **Karaoke caption:** a caption where the word being spoken is highlighted.
- **SRT:** a plain-text caption file: cue number, start and end time, text.
- **Chapters:** `0:00 Intro`-style lines in a YouTube description that become clickable sections.
- **Segment and concat:** each step is encoded as its own small video, then ffmpeg joins them by copying the data
  (stream copy), which is fast and lossless.
- **Check mode:** a dry run that validates the script and draws one still per step, with no audio and no network.

## What you write

A lesson is a list of steps. Each step is one line of narration and one slide state:

```python
STEPS = [
    {"t": {"tpl": "flow", "kicker": "How it works", "title": "Retrieve, then generate",
           "boxes": [["1. Question", "from the user", "accent"],
                     ["2. Retrieve", "the most relevant chunks", "gold"],
                     ["3. Generate", "an answer from those chunks", "green"]]},
     "say": "RAG fixes that in three steps. Take the question. Retrieve ...",
     "chapter_name": "How RAG works"},
]
```

A Short is four or five beats. Each beat is a headline, a line of narration and a small animated visual:

```python
BEATS = [
    {"headline": "Function calling.",
     "say": "Function calling is how a model asks to use a tool. Your app defines the tool, and your app runs it.",
     "visual": {"type": "loop", "items": ["model asks", "app runs", "result back"]}},
]
```

Full examples: [`examples/lesson_example.py`](examples/lesson_example.py) and [`examples/short_example.py`](examples/short_example.py).

## What you get

| | Slide lesson | Short |
|---|---|---|
| Video | 1920x1080, 30 fps, H.264/AAC | 1080x1920, 30 fps, H.264/AAC |
| Narration | Text-to-speech per step (edge-tts) | Text-to-speech per beat, faster delivery |
| Captions | `captions.srt`, one cue per step | Word-by-word karaoke captions burned in, plus `captions.srt` |
| Metadata | `youtube.txt`: title, description, chapters computed from real audio lengths, tags | `youtube.txt`: title, description, tags |
| Layouts | 16 slide templates: title, section, bullets, two columns, table, code, flow, bars, chat, tokens, callout, steps, roadmap, quiz, recap, end | 5 animated visuals: big number, gauge, versus, loop, thermometer |

## How it works

```mermaid
flowchart LR
    A[script.py<br/>META + STEPS or BEATS] --> B[load + validate]
    B --> C[edge-tts<br/>MP3 per step]
    C --> D[Pillow<br/>frames]
    D --> E[ffmpeg<br/>segment per step]
    E --> F[ffmpeg concat<br/>no re-encode]
    F --> G[video.mp4<br/>captions.srt<br/>youtube.txt]
```

The full walkthrough, with the exact timings and settings, is in [docs/how-it-works.md](docs/how-it-works.md).

1. **Load and validate.** The script is imported as a module. Every step needs narration and a known template. Any
   word listed in your local `banned_words.txt` (company or employer names, say) fails the build, so nothing
   private slips into a public video.
2. **Narrate.** Each step's text goes to edge-tts. For Shorts the engine also keeps the word-boundary events, so it
   knows the exact start time of every spoken word.
3. **Draw.** Pillow paints each slide. A short build-in animation is rendered frame by frame, then the final frame
   is held for the rest of the narration. Shorts are drawn frame by frame for the whole beat, so the highlighted
   caption word moves exactly with the voice.
4. **Encode.** ffmpeg encodes one segment per step, then joins them without re-encoding. Chapter times come from
   the measured audio lengths, so they always match the video.
5. **Check mode.** `--check` skips audio and writes one still per step, which makes layout problems visible in
   seconds. The tests and CI use it, so they need no network.

## Run it

Needs Python 3.11+ and ffmpeg on your PATH.

```bash
pip install -r requirements.txt

python -m videoengine.slides examples/lesson_example.py --check   # stills only, no audio, no network
python -m videoengine.shorts examples/short_example.py --check    # Short stills, no audio, no network
python -m videoengine.slides examples/lesson_example.py           # output/lesson_example/video.mp4
python -m videoengine.shorts examples/short_example.py            # output/shorts/short_example/video.mp4
python -m videoengine.covers                                      # output/covers/example_cover.jpg
python -m videoengine.thumbnails                                  # output/thumbnails/*.jpg

python -m pytest -q                                               # check-mode tests, no network
```

Check-mode stills go to `output/_check/<id>/` and `output/shorts/_check/<id>/`. A full build needs network access
for the voice. If `video.mp4` already exists, the build prints `skip (built)`; add `--force` to rebuild. On my
machine the example lesson built as a 1.0-minute video (6 steps) and the example Short as 27.8 s (4 beats); both
are example content, not results.

Settings come from environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `VE_SERIES` | `My Course` | Series name in the footer, thumbnails and metadata |
| `VE_REPO_URL` | placeholder | Code link written into lesson descriptions |
| `VE_VOICE` | `en-IN-PrabhatNeural` | Any edge-tts voice, e.g. `en-US-GuyNeural` |
| `VE_FONT_DIR` | auto | Folder with your own fonts (Segoe UI on Windows, DejaVu on Linux, Arial on macOS by default) |

Copy `banned_words.example.txt` to `banned_words.txt` to switch on the private-word check. That file is gitignored.

## Growth and upload tooling

After the videos exist, a channel still needs thumbnails tested, titles tuned, Shorts prepared for upload and
lesson pages published. These tools do that from data files, with no API calls and nothing channel-specific in the
code. Full guide: [docs/growth-tooling.md](docs/growth-tooling.md).

```bash
cp channel.example.json channel.json      # your playlist links, video ids, episode map (git-ignored)

python -m videoengine.hooks examples/hooks.example.csv                   # batch thumbnails + contact sheets
python -m videoengine.ab_thumbs examples/ab_thumbs.example.json          # A/B variants on one comparison sheet
python -m videoengine.growth ab --a 4000 120 --b 4100 165                # was the new thumbnail or title better?
python -m videoengine.growth titles examples/title_experiments.example.csv   # title checks + rollback log
python -m videoengine.growth pinned --config channel.json                # one pinned comment per episode
python -m videoengine.batch_shorts examples/shorts_batch.example.json --out shorts/   # many Short scripts from one spec
python -m videoengine.upload_prep --scripts shorts --config channel.json # rendered Shorts -> upload/shorts/
python -m videoengine.lessons --lessons examples/lessons --out site/lessons  # Markdown lesson pages + index
python -m videoengine.shorts_standard hook "Never paste these 3 things"   # Shorts standard: hook, CTA, tags
python -m videoengine.daily_cap examples/upload_queue.example.csv --start 2026-01-05 --cap en=2 --slots en=09:30,11:00   # daily upload cap
python -m videoengine.seo_update examples/seo_update/videos examples/seo_update/changes.example.json   # SEO diff
python -m videoengine.trend_sweep examples/trend_sweep/candidates.example.csv --config examples/trend_sweep/config.example.json \
    --titles examples/trend_sweep/stock_titles.example.txt --queue examples/trend_sweep/queue.example.csv --today 2026-01-05   # daily sweep
python -m videoengine.weekly_review examples/weekly_review/metrics.example.csv --week "5-11 Jan 2026"   # weekly review
python -m videoengine.fixes_json examples/parallel_builders/videos examples/parallel_builders/review.example.md   # review fixes (dry run)
python -m videoengine.hashtag_gate examples/parallel_builders/videos --config examples/parallel_builders/gate.example.json   # pre-upload gate
python -m videoengine.shared_files retime queue.csv tip_07_en "2026-01-06 12:30" --tag move0106   # one queue row, time only
```

| Tool | Input | Output |
|---|---|---|
| `hooks` | CSV of hook, highlight word, visual, tag | thumbnails + contact sheets |
| `ab_thumbs` | JSON of variants per video | variant thumbnails + `_SHEET.jpg` |
| `growth ab` | impressions and clicks for A and B | CTR, lift, z, p and a verdict |
| `growth titles` | CSV of old/new titles | checks + `title_changes.md` with review dates |
| `growth pinned` | channel config | `pinned_comments.json` + a paste file |
| `batch_shorts` | JSON spec | one Short script per entry (+ covers) |
| `upload_prep` | Short scripts + renders | `.mp4`, `.srt`, `.txt` metadata per Short |
| `lessons` | lesson scripts (+ `youtube.txt` chapters) | one Markdown page per lesson + index |
| `shorts_standard` | hook text, or specific tag phrases (+ a standard JSON) | hook problems, or capped tags with the Studio char count |
| `daily_cap` | CSV upload queue + caps, slots, priority order | per-day counts and moves (`--write` rewrites the queue) |
| `seo_update` | folder of `jobs.json` + proposed title/description/tag changes (JSON or CSV) | metadata-only diff as JSON: per video and field, old -> new, with failed checks |
| `trend_sweep` | candidate topics (CSV or JSON) + official domains + stock titles (+ the upload queue) | ranked research table (Markdown, CSV or JSON) with a score breakdown and BUILD / MOVE / SKIP per topic, plus queued items that air after their event |
| `fixes_json` | folder of `jobs.json` + fixes as JSON (or ```` ```json ```` blocks in a Markdown review) | each fix applied only if its old text occurs exactly once; file format kept; dry run unless `--write --tag` (backup `.before_<tag>`) |
| `hashtag_gate` | folder of `jobs.json` (+ a gate JSON) | per job: hashtag line (count, length, characters, duplicates, banned words, tail) and tag problems; exit 1 on any |
| `shared_files` | a shared file (the upload queue, a log) | append-only lines, or one queue row moved to a new time in place; LF kept, backup first |
| `weekly_review` | per-video metrics CSV (title, series, language, published, views, engaged views, stayed %, avg % viewed, subscribers, traffic source) | Markdown (or JSON) weekly review: retention, swipe rate, subscribers by series, medians by series, language, weekday and slot, small-sample warnings, keep / try / drop per series |

Which long video a Short links to is looked up from data: the script's `related_video`, then the config by id or
number prefix, then `source_episode`, then a default. A Short with no match is still prepared, without the link.

### SEO update for scheduled videos

`seo_update` answers "what exactly would this keyword pass change?" before anyone touches YouTube Studio. Point it at
the folder of per-video `jobs.json` files and a JSON or CSV of proposed titles, descriptions and tags. It writes a
JSON diff with only the fields that really change (old -> new, CRLF and leading or trailing spaces ignored) and runs the checks on
each new value: title rules, an optional keyword-first and question-only rule, description length, and tags under
Studio's 500-character count. It reads `jobs.json` only: no video file is opened and no API is called. Details:
[docs/growth-tooling.md](docs/growth-tooling.md#seo-update-for-scheduled-videos).

### Trend sweep

`trend_sweep` turns the morning sweep of official sources into a scored, written-down decision per topic. Each
candidate gets points for urgency (days to its event or deadline), an official source, a search suggestion and
audience fit, one column each. A topic whose source URL is not on an official domain (exact match on the host or a
subdomain, so look-alike hosts fail) is capped below the build threshold, so it is never built. A topic that a made
video already covers, in any series, is MOVE (pull that video forward) instead of BUILD. Advice-only topics and
passed dates are SKIP. With the upload queue it also flags queued videos that would air after their event. It reads
files only. The daily template and the rules are in [docs/trend-sweep-template.md](docs/trend-sweep-template.md);
details in [docs/growth-tooling.md](docs/growth-tooling.md#trend-sweep).

### Weekly analytics review

`weekly_review` reads one CSV export of per-video metrics and writes the same review every week, from the same
written rules. Retention is stayed-to-watch % and average % viewed; swipe rate is defined as 100 - stayed %, and is
only reported where stayed % is given. It adds subscribers and subscribers per 1,000 views by series, medians by
series, language, weekday and slot, and a keep / try / drop line per series. Any number that rests on fewer than 8
videos is marked `*` and listed as "direction only, not proof", and a series with fewer than 8 videos is never
dropped. Missing values (`n/a`, a dash, an empty cell) are left out, never read as 0. On the fictional example
(27 videos, three series), the review comes out like this:

| Series | Videos | Median stayed % | Median swipe % | Subs per 1k views | Decision |
|---|---|---|---|---|---|
| Quick facts | 12 | 64.4 | 35.6 | 1.52 | KEEP |
| Money basics | 10 | 50.5 | 49.5 | 0.55 | DROP |
| Office humour | 5* | 65.4* | 34.6* | 2.14* | KEEP (direction only) |

All videos: median stayed 60.9%, 1.21 subscribers per 1,000 views. Synthetic data; the numbers show the rules at
work, not a real channel. The weekly routine is in [docs/weekly-review-template.md](docs/weekly-review-template.md);
the rules in [docs/growth-tooling.md](docs/growth-tooling.md#weekly-analytics-review).

### Parallel builders

Several builders can work at once if the rules are written down and the mechanical ones are enforced. Each builder
uses its own file prefix and stops at STAGED; an independent, read-only auditor gives PUBLISH-OK or sends text
fixes as JSON; the coordinator applies the fixes, sets the markers and swaps the staged files in, keeping the
originals. `fixes_json` applies a fix only when its old text occurs exactly once and keeps each file's format, so
the diff is only the fixed lines. `shared_files` keeps shared files append-only and lets a queue edit change one
row's time and nothing else. `hashtag_gate` stops an upload without a full hashtag line and tag list. The rules,
the re-cut lane, a worked example and checklists are in [docs/parallel-builders.md](docs/parallel-builders.md).

## Layout

```
videoengine/
    slides.py       slide-lesson engine (templates, narration, encode, chapters)
    shorts.py       Shorts engine (word-timed karaoke captions, animated visuals)
    thumbnails.py   16:9 thumbnails in three styles
    covers.py       9:16 Short covers
    settings.py     series name, voice, fonts, banned words
    config.py       channel config for the growth tools (channel.json / VE_CONFIG)
    hooks.py        batch thumbnails from a hooks CSV, contact sheets
    ab_thumbs.py    thumbnail A/B variants and comparison sheet
    growth.py       title experiments, CTR A/B test, pinned comments
    batch_shorts.py Short scripts from one JSON spec
    upload_prep.py  rendered Shorts -> upload folder with metadata
    lessons.py      Markdown lesson pages from lesson scripts
    shorts_standard.py  Shorts hook check, call to action, about line, Studio tag count
    daily_cap.py    per-language daily upload cap over a CSV queue
    seo_update.py   metadata-only diff of proposed SEO changes against jobs.json
    trend_sweep.py  daily sweep: official-source rule, stock duplicate check, scored BUILD/MOVE/SKIP table
    weekly_review.py  weekly analytics review: retention, swipe rate, subscribers by series, keep/try/drop
    fixes_json.py   apply reviewed exact-once text fixes to jobs.json, keeping the file format
    hashtag_gate.py hashtag line and tag checks before upload
    shared_files.py append-only lines and time-only queue edits, with backups
examples/           lesson_example.py · short_example.py · lessons/ · shorts/ · seo_update/ · trend_sweep/ · weekly_review/ · parallel_builders/ · *.example.csv/json inputs
tests/              test_check_mode.py (rendering) · test_growth_tools.py, test_shorts_standard.py, test_daily_cap.py, test_seo_update.py, test_trend_sweep.py, test_weekly_review.py, test_fixes_json.py, test_hashtag_gate.py, test_shared_files.py
docs/               README.md (index) · how-it-works.md · growth-tooling.md · trend-sweep-template.md · weekly-review-template.md · parallel-builders.md · the four preview images
channel.example.json  copy to channel.json (git-ignored) for the growth tools
output/             created by the engines, git-ignored
banned_words.example.txt   copy to banned_words.txt (git-ignored) to switch on the private-word check
.github/            CI workflow
```

## Limits

- edge-tts is a free online service with no guarantees. Swap `synth_words` / `_tts` for another TTS if you need one
  you control.
- Narration speed and slide timing are tuned for teaching. A faster or slower voice may need different
  `ANIM`/`PAD` values in `slides.py`.
- Text that is too long for a template is shrunk or wrapped, not rejected. Run `--check` and look at the stills
  before a full build.

## License

MIT

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [CHANGELOG](CHANGELOG.md).
