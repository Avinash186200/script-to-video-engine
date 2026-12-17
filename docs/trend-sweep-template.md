# Trend sweep: daily template

Copy this file to your notes as `sweep_YYYY-MM-DD.md` each morning and fill it in. It takes 20-30 minutes. The
research table at the end is the same data `videoengine.trend_sweep` reads, so you can paste the candidate rows into
a CSV and let the tool score them, check the stock and run the timely check:

```bash
python -m videoengine.trend_sweep sweep_candidates.csv --config sweep_config.json \
    --titles stock_titles.txt --jobs videos/ --queue upload_queue.csv
```

How the scoring works is in [growth-tooling.md](growth-tooling.md#trend-sweep).

## The rules

1. **Official sources only.** A fact goes into a video only if an official source (a government department,
   regulator, public body or the organiser of the event) states it. News reports and blogs can point you to a topic;
   they cannot be the source. Without an official URL a candidate cannot score above the cap, so it is never built
   or moved. Find the official notice first.
2. **Record the source.** Write the exact URL and the date on the notice for every candidate. The URL goes in the
   description of the video, too.
3. **Check every series before building.** Search the titles of all your series, not just the one the topic seems to
   belong to. A topic can already be covered under another series name. If a made video covers it, pull that video
   forward instead of building a new one.
4. **Facts, not advice.** No topic that can only be told as personal medical, financial or legal advice ("which plan
   should you buy", "what to take for a fever"). Explain what changed, the date and where to check; never what the
   viewer should do with their health or money. Mark such topics `advice=yes` and they are skipped.
5. **Non-political.** Skip party news, elections and opinions, even from official sources.
6. **Air before the date.** A timely video goes out a few days before its date, or within a day of the news. A queued
   video that would air after its event is moved earlier or retired, never left in place.

## Header

- Date and time of the sweep:
- Window: news since the last sweep, and videos queued for the next 7 days.

## Sources checked

List every source you opened, even when it had nothing new. A source that did not load is written down too, so the
next sweep covers it first.

| Source (official site) | Opened? | Latest item and its date | Candidate? |
|---|---|---|---|
| example.gov press releases | yes | | |
| regulator.example.org circulars | yes | | |
| weather.example.net bulletins | did not load | | |

## Candidates (the research table)

One row per topic. `search_suggest` is yes when the phrase appears in the search box suggestions as you type it.
`audience_fit` is 0-3: how closely the topic fits the people who watch your channel.

| id | topic | event_date | deadline | source_url | search_suggest | audience_fit | advice | notes |
|---|---|---|---|---|---|---|---|---|
| c1 | | YYYY-MM-DD | | https:// | yes / no | 0-3 | yes / no | |

## Stock check

For each candidate, the search you ran over every series and what it found.

| Candidate | Searched (all series) | Closest made video | Covered? |
|---|---|---|---|
| c1 | | | yes / no |

## Decisions

| Candidate | Decision | Why | Action |
|---|---|---|---|
| c1 | BUILD / MOVE / SKIP | | e.g. build today for the next live slot; or move `item` from YYYY-MM-DD to YYYY-MM-DD |

- **BUILD:** a new topic with an official source and a score at or above the build threshold.
- **MOVE:** a made video already covers it; pull that video forward so it airs on or before the date.
- **SKIP:** no official source, the date has passed, an advice topic, already covered with nothing to gain, or a low
  score. Write the reason down; a skipped topic may come back tomorrow.

## Timely check

Videos queued for the coming days that are tied to a date. Anything that airs after its event moves earlier or
leaves the queue.

| Queued item | Airs | Event date | OK? | Action |
|---|---|---|---|---|
| | YYYY-MM-DD HH:MM | YYYY-MM-DD | yes / late | |

## Follow-ups for the next sweep

- Sources that did not load:
- Dates to re-check on the official site:
- Candidates to look at again:
