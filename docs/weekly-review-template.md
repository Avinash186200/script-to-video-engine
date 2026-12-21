# Weekly analytics review: template

Once a week, about 20 minutes. Export the numbers, let `videoengine.weekly_review` write the review, then make at
most a few decisions and write them down. How the numbers and the rules work is in
[growth-tooling.md](growth-tooling.md#weekly-analytics-review).

## 1. Export

From your analytics tool, export one row per video for the past seven days, with these columns (names may be the
Studio ones, such as `Stayed to watch (%)`):

| Column | Needed for |
|---|---|
| title, series | everything (required) |
| language, published (date and time) | medians by language, weekday and slot |
| views, engaged views | totals, subscribers per 1,000 views |
| stayed to watch %, average % viewed | retention and swipe rate |
| subscribers gained | subscribers by series, keep / try / drop |
| traffic source | views by traffic source (optional) |

Add a `series` column by hand if the export has none. Leave a cell empty, or write `n/a` or `-`, when a number is
not shown yet; never type 0 for "not known".

## 2. Run

```bash
python -m videoengine.weekly_review weekly_metrics.csv --week "5-11 Jan 2026" --out reviews/2026-01-11.md
```

Keep each week's file. Next week's review is easier to read next to last week's.

## 3. Read, in this order

1. **Missing values.** If a column is mostly missing, the export was too early: the numbers fill in over a day or
   two.
2. **Small-sample warnings.** Anything marked `*` rests on fewer than 8 videos: it shows a direction, it proves
   nothing. Do not move a slot or end a series on a `*` number.
3. **Retention.** Stayed % is the hook: did the first second make people stay? Swipe % is the same number seen from
   the other side (100 - stayed %). Average % viewed is the body: did the rest hold them?
4. **Subscribers by series.** Subscribers per 1,000 views compares series of different sizes fairly.
5. **Keep / try / drop.** The tool's call, with its reasons.

## 4. Decide and write it down

Copy this block into the review file and fill it in:

```markdown
## Decisions, week of ____

- KEEP: ____ (make more of the same; note what is working: topic, hook style, length)
- TRY: ____ (change ONE thing next week: the hook, the length or the slot; write which)
- DROP: ____ (stop new videos in this series; finish what is already made)
- Slot or weekday change: ____ (only if the number has no `*`)
- Check next week: ____
```

## Rules

1. **One change at a time.** A TRY changes one thing, so next week's review can tell what helped.
2. **Small samples point, they do not prove.** A `*` number can start a TRY; it cannot end a series or move every
   upload.
3. **Missing is not zero.** A missing value is left out of the review, not counted as a bad result.
4. **Same rules every week.** Change `--min-n` or `--drop-gap` only on purpose, and write the change down in the
   review file.
