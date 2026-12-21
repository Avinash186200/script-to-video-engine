"""Tests for videoengine.weekly_review. Pure functions plus the CLI on the example CSV and temp files."""
import datetime as dt
import json
from pathlib import Path

import pytest

from videoengine import weekly_review as wr

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "weekly_review" / "metrics.example.csv"
HEADER = "title,series,language,published,views,engaged_views,stayed_pct,avg_pct_viewed,subs_gained\n"


def row(**over):
    r = {"title": "A video", "series": "S", "language": "en", "published": "2026-01-05 09:30", "views": "1000",
         "engaged_views": "700", "stayed_pct": "60", "avg_pct_viewed": "70", "subs_gained": "2"}
    r.update(over)
    return r


def videos(*rows):
    return wr.parse_rows(list(rows))["videos"]


def write_csv(tmp_path, text, name="m.csv"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


# ------------------------------------------------------------------ headers
@pytest.mark.parametrize("header, field", [
    ("Stayed to watch (%)", "stayed_pct"),
    ("Average percentage viewed (%)", "avg_pct_viewed"),
    ("Subscribers gained", "subs_gained"),
    ("Subscribers", "subs_gained"),
    ("Engaged views", "engaged_views"),
    ("Video publish time", "published"),
    ("VIDEO TITLE", "title"),
    ("  Traffic   source ", "traffic_source"),
    ("stayed_pct", "stayed_pct"),
    ("Lang", "language"),
])
def test_header_aliases(header, field):
    assert wr.ALIASES[wr.normalise_header(header)] == field


def test_unknown_columns_are_ignored_and_listed():
    parsed = wr.parse_rows([{**row(), "Impressions": "5000", "Content": "x"}])
    assert parsed["ignored_columns"] == ["Impressions", "Content"]
    assert len(parsed["videos"]) == 1


def test_missing_required_column_is_an_error():
    with pytest.raises(ValueError, match="missing required column.*series"):
        wr.parse_rows([{"title": "A", "views": "1"}])


def test_two_columns_with_the_same_meaning_are_an_error():
    with pytest.raises(ValueError, match="both mean subs_gained"):
        wr.parse_rows([{**row(), "Subscribers": "3"}])


# ------------------------------------------------------------------ values
@pytest.mark.parametrize("cell", ["", "  ", "n/a", "N/A", "na", "-", "--", "\u2013", "\u2014", "None", "null"])
def test_missing_markers_become_none(cell):
    v = videos(row(stayed_pct=cell, avg_pct_viewed=cell, subs_gained=cell, views=cell))[0]
    assert v["stayed_pct"] is None and v["avg_pct_viewed"] is None
    assert v["subs_gained"] is None and v["views"] is None
    assert v["swipe_pct"] is None


@pytest.mark.parametrize("cell, value", [("1,234", 1234.0), ("62.5%", 62.5), (" 62.5 % ", 62.5), ("0", 0.0),
                                         ("12,345,678", 12345678.0)])
def test_numbers_with_commas_and_percent(cell, value):
    assert wr.parse_number(cell, "views", "t") == value


def test_negative_subscribers_are_allowed():
    assert videos(row(subs_gained="-3"))[0]["subs_gained"] == -3


@pytest.mark.parametrize("field, cell, msg", [
    ("views", "abc", "not a number"),
    ("views", "-1", "cannot be negative"),
    ("engaged_views", "-5", "cannot be negative"),
    ("stayed_pct", "101", "between 0 and 100"),
    ("stayed_pct", "-1", "between 0 and 100"),
    ("avg_pct_viewed", "-2", "cannot be negative"),
    ("views", "nan", "finite"),
    ("views", "inf", "finite"),
])
def test_bad_numbers(field, cell, msg):
    with pytest.raises(ValueError, match=msg):
        videos(row(**{field: cell}))


def test_avg_pct_viewed_above_100_is_allowed_for_loops():
    assert videos(row(avg_pct_viewed="134.5"))[0]["avg_pct_viewed"] == 134.5


def test_swipe_is_100_minus_stayed():
    assert videos(row(stayed_pct="62.4"))[0]["swipe_pct"] == pytest.approx(37.6)


@pytest.mark.parametrize("cell, date, slot", [
    ("2026-01-05", "2026-01-05", None),
    ("2026-01-05 09:30", "2026-01-05", "09:00"),
    ("2026-01-05T19:05", "2026-01-05", "19:00"),
    ("2026-01-05 13:00:59", "2026-01-05", "13:00"),
    ("Jan 5, 2026", "2026-01-05", None),
    ("5 Jan 2026", "2026-01-05", None),
])
def test_published_formats_weekday_and_slot(cell, date, slot):
    v = videos(row(published=cell))[0]
    assert v["published"] == date and v["weekday"] == "Mon" and v["slot"] == slot


def test_explicit_slot_wins_over_published_time():
    v = videos({**row(published="2026-01-07 09:30"), "slot": "morning"})[0]
    assert v["slot"] == "morning" and v["weekday"] == "Wed"


def test_bad_date_is_an_error():
    with pytest.raises(ValueError, match="row 2: published"):
        videos(row(published="05/01/2026"))


def test_missing_published_leaves_weekday_and_slot_empty():
    v = videos(row(published="n/a"))[0]
    assert v["date"] is None and v["weekday"] is None and v["slot"] is None


def test_empty_series_and_language_become_unknown():
    v = videos(row(series="", language="-"))[0]
    assert v["series"] == "unknown" and v["language"] == "unknown"


def test_total_row_is_skipped_and_empty_title_is_an_error():
    parsed = wr.parse_rows([row(title="Total", series=""), row()])
    assert parsed["skipped_total_rows"] == 1 and len(parsed["videos"]) == 1
    with pytest.raises(ValueError, match="row 2: empty title"):
        videos(row(title="  "))


def test_load_csv_with_bom_and_quoted_commas(tmp_path):
    p = tmp_path / "m.csv"
    p.write_text(HEADER + '"Why, really?",S,en,2026-01-05,"1,500",900,61,70,3\n', encoding="utf-8-sig")
    v = wr.load_csv(p)["videos"][0]
    assert v["title"] == "Why, really?" and v["views"] == 1500


def test_load_csv_header_only_and_empty(tmp_path):
    assert wr.load_csv(write_csv(tmp_path, HEADER))["videos"] == []
    with pytest.raises(ValueError, match="missing required"):
        wr.load_csv(write_csv(tmp_path, "views,stayed_pct\n", "h.csv"))
    with pytest.raises(ValueError, match="empty file"):
        wr.load_csv(write_csv(tmp_path, "", "e.csv"))


@pytest.mark.parametrize("text", ["Title,Series,Views,Views\nA,x,1,2\n", "Title,Series,Views,Views\n"])
def test_load_csv_identical_headers_are_an_error(tmp_path, text):
    with pytest.raises(ValueError, match="both mean views"):
        wr.load_csv(write_csv(tmp_path, text))


def test_cli_identical_headers_exit_2(tmp_path, capsys):
    assert wr.main([str(write_csv(tmp_path, "Title,Series,Views,Views\nA,x,1,2\n"))]) == 2
    assert "both mean views" in capsys.readouterr().err


@pytest.mark.parametrize("data, row_no", [("A,S,en,2026-01-05,1,1,60,70,1,EXTRA\n", 2),
                                          ("A,S,en,2026-01-05,1,1,60,70,1\nB,S,en,2026-01-05,1,1,60,70,1,X\n", 3)])
def test_extra_cells_error_names_the_row(tmp_path, data, row_no):
    with pytest.raises(ValueError, match=rf"m\.csv row {row_no}: more cells than the header"):
        wr.load_csv(write_csv(tmp_path, HEADER + data))


def test_load_csv_row_with_extra_cells(tmp_path):
    with pytest.raises(ValueError, match="more cells than the header"):
        wr.load_csv(write_csv(tmp_path, HEADER + "A,S,en,2026-01-05,1,1,60,70,1,EXTRA\n"))


# ------------------------------------------------------------------ medians and totals
def test_stat_median_and_sum_skip_missing():
    vs = videos(row(stayed_pct="50"), row(stayed_pct="n/a"), row(stayed_pct="70"), row(stayed_pct="60"))
    assert wr.stat(vs, "stayed_pct") == {"value": 60, "n": 3}
    assert wr.stat(vs, "views", "sum") == {"value": 4000, "n": 4}
    assert wr.stat(videos(row(stayed_pct="-")), "stayed_pct") == {"value": None, "n": 0}


def test_even_count_median_is_the_mean_of_the_middle_two():
    vs = videos(*(row(stayed_pct=str(x)) for x in (40, 50, 60, 90)))
    assert wr.stat(vs, "stayed_pct")["value"] == 55


def test_subs_per_1k_uses_rows_with_both_numbers():
    vs = videos(row(views="1000", subs_gained="2"), row(views="3000", subs_gained="10"),
                row(views="n/a", subs_gained="50"), row(views="9000", subs_gained="-"))
    assert wr.subs_per_1k(vs) == {"value": pytest.approx(3.0), "n": 2}
    assert wr.subs_per_1k(videos(row(views="0", subs_gained="1")))["value"] is None


def test_group_stats_by_series_language_weekday_slot():
    vs = videos(row(series="B", language="hi", published="2026-01-06 19:00", stayed_pct="40"),
                row(series="A", published="2026-01-05 09:10", stayed_pct="50"),
                row(series="A", published="2026-01-11 09:50", stayed_pct="70"),
                row(series="A", published="n/a", stayed_pct="90"))
    series = wr.group_stats(vs, "series")
    assert [(g["group"], g["n"], g["stayed_pct"]["value"]) for g in series] == [("A", 3, 70), ("B", 1, 40)]
    assert series[0]["swipe_pct"]["value"] == 30
    assert [g["group"] for g in wr.group_stats(vs, "language")] == ["en", "hi"]
    days = wr.group_stats(vs, "weekday")
    assert [(g["group"], g["n"]) for g in days] == [("Mon", 1), ("Tue", 1), ("Sun", 1)]   # Mon..Sun order
    slots = wr.group_stats(vs, "slot")
    assert [(g["group"], g["n"], g["stayed_pct"]["value"]) for g in slots] == [("09:00", 2, 60), ("19:00", 1, 40)]


def test_filter_dates_inclusive_and_drops_undated():
    vs = videos(row(published="2026-01-04"), row(published="2026-01-05"), row(published="2026-01-11"),
                row(published="2026-01-12"), row(published="n/a"))
    got = wr.filter_dates(vs, dt.date(2026, 1, 5), dt.date(2026, 1, 11))
    assert [v["published"] for v in got] == ["2026-01-05", "2026-01-11"]
    assert len(wr.filter_dates(vs)) == 5


# ------------------------------------------------------------------ small-sample warning
def test_small_sample_warning_per_metric():
    rows = [row(series="Big", stayed_pct=str(50 + i)) for i in range(8)]
    rows += [row(series="Small", stayed_pct="70") for _ in range(7)]
    rows[0]["avg_pct_viewed"] = "n/a"   # Big: 8 videos, but avg % viewed from 7
    res = wr.review(wr.parse_rows(rows))
    found = {(w["by"], w["group"]): w for w in res["small_sample"]}
    assert found[("series", "Small")]["metrics"] == {"stayed_pct": 7, "avg_pct_viewed": 7, "subs_per_1k": 7}
    assert found[("series", "Big")]["metrics"] == {"avg_pct_viewed": 7}
    assert ("language", "en") not in found   # 15 videos


def test_min_n_is_configurable():
    rows = [row(stayed_pct=str(50 + i)) for i in range(3)]
    assert wr.review(wr.parse_rows(rows), min_n=3)["small_sample"] == []
    assert wr.review(wr.parse_rows(rows))["small_sample"]
    with pytest.raises(ValueError, match="min_n"):
        wr.review(wr.parse_rows(rows), min_n=0)
    with pytest.raises(ValueError, match="drop_gap"):
        wr.review(wr.parse_rows(rows), drop_gap=float("nan"))


def test_markdown_marks_small_cells_with_a_star():
    rows = [row(series="Big", stayed_pct="60") for _ in range(8)] + [row(series="Tiny", stayed_pct="65")]
    md = wr.to_markdown(wr.review(wr.parse_rows(rows)))
    table = md.split("## Medians by series")[1].split("##")[0]
    assert "| Big | 8 | 60.0 | 40.0 |" in table
    assert "| Tiny | 1* | 65.0* | 35.0* |" in table
    assert "fewer than 8 videos behind the number: direction only, not proof" in table
    assert "- series = Tiny (1 video): stayed % n = 1" in md


# ------------------------------------------------------------------ keep / try / drop
def _decisions(rows, **kw):
    return {d["series"]: d for d in wr.review(wr.parse_rows(rows), **kw)["decisions"]}


def _series(name, n, stayed, views, subs):
    return [row(series=name, stayed_pct=str(stayed), views=str(views), subs_gained=str(subs)) for _ in range(n)]


def test_keep_drop_and_try():
    rows = (_series("Good", 8, 70, 1000, 3) + _series("Bad", 8, 45, 1000, 0) + _series("Mixed", 8, 72, 1000, 0)
            + _series("Mid", 8, 60, 1000, 2))
    d = _decisions(rows)   # all videos: median stayed 65, subs per 1k 1.25
    assert d["Good"]["decision"] == "KEEP"
    assert d["Bad"]["decision"] == "DROP"
    assert d["Mixed"]["decision"] == "TRY" and "mixed signals" in d["Mixed"]["reasons"][-1]
    assert d["Mid"]["decision"] == "TRY"
    assert d["Good"]["reasons"][0].startswith("median stayed 70.0% vs 65.0% for all videos (+5.0 points)")


def test_drop_needs_both_the_gap_and_low_subscribers():
    rows = _series("Low stay, ok subs", 8, 45, 1000, 3) + _series("Top", 8, 70, 1000, 1)
    assert _decisions(rows)["Low stay, ok subs"]["decision"] == "TRY"


def test_drop_gap_is_configurable():
    rows = _series("Good", 8, 70, 1000, 3) + _series("Bad", 8, 60, 1000, 0)   # all: 65; Bad is 5 below
    assert _decisions(rows)["Bad"]["decision"] == "TRY"
    assert _decisions(rows, drop_gap=5)["Bad"]["decision"] == "DROP"


def test_small_series_is_never_dropped_and_keep_is_direction_only():
    rows = _series("Good", 8, 70, 1000, 3) + _series("Bad", 7, 40, 1000, 0) + _series("Star", 3, 80, 1000, 9)
    d = _decisions(rows)
    assert d["Bad"]["decision"] == "TRY" and "too few to drop" in d["Bad"]["reasons"][-1]
    assert d["Star"]["decision"] == "KEEP (direction only)"
    assert "direction only, not proof" in d["Star"]["reasons"][-1]


def test_no_stayed_data_is_try():
    rows = _series("Good", 8, 70, 1000, 3) + [row(series="Blank", stayed_pct="n/a") for _ in range(8)]
    d = _decisions(rows)["Blank"]
    assert d["decision"] == "TRY" and "not enough data" in d["reasons"][0]


# ------------------------------------------------------------------ the example and the Markdown
def test_example_review():
    res = wr.review(wr.load_csv(EXAMPLE), week="5-11 Jan 2026")
    assert res["videos"] == 27 and res["skipped_total_rows"] == 1
    assert res["missing"] == {"stayed_pct": 1, "avg_pct_viewed": 1, "views": 0, "subs_gained": 1, "published": 0}
    assert {d["series"]: d["decision"] for d in res["decisions"]} == {
        "Quick facts": "KEEP", "Money basics": "DROP", "Office humour": "KEEP (direction only)"}
    assert res["overall"]["stayed_pct"] == {"value": pytest.approx(60.85), "n": 26}
    assert res["overall"]["views_total"]["value"] == 90423
    assert [r["group"] for r in res["by"]["slot"]] == ["09:00", "13:00", "19:00"]
    assert [r["group"] for r in res["by"]["traffic_source"]] == ["Shorts feed", "Search", "Browse features"]


def test_example_markdown_sections():
    md = wr.review_csv(EXAMPLE, week="5-11 Jan 2026")
    for heading in ("# Weekly review: 5-11 Jan 2026", "## Definitions", "## Retention", "## Subscribers by series",
                    "## Medians by series", "## Medians by language", "## Medians by weekday", "## Medians by slot",
                    "## Views by traffic source", "## Small-sample warnings", "## Keep / try / drop", "## Notes"):
        assert heading in md
    assert "**Swipe %** = 100 - stayed %" in md
    assert "| Money basics | **DROP** |" in md
    assert "| Office humour | 5* | 24* | 4.0* | 2.14* |" in md
    assert "Missing values (left out, never counted as 0): stayed_pct 1, avg_pct_viewed 1, subs_gained 1." in md
    assert "Skipped 1 \"Total\" row(s)." in md
    assert md.endswith("\n") and " nan" not in md.lower()


def test_markdown_escapes_pipes_in_titles_and_groups():
    rows = [row(title=f"A | B {i}", series="x|y", stayed_pct=str(50 + i)) for i in range(6)]
    md = wr.to_markdown(wr.review(wr.parse_rows(rows)))
    assert "A \\| B 5 (55.0)" in md and "| x\\|y |" in md


def test_markdown_without_traffic_source_or_videos():
    md = wr.to_markdown(wr.review(wr.parse_rows([row()])))
    assert "## Views by traffic source" not in md and "# Weekly review: all rows in the file" in md
    empty = wr.to_markdown(wr.review(wr.parse_rows([row(published="2026-01-01")]), start=dt.date(2026, 2, 1)))
    assert "No videos in this period" in empty and "# Weekly review: 2026-02-01 to ..." in empty


def test_summary_line_counts_one_video_in_the_singular():
    md = wr.to_markdown(wr.review(wr.parse_rows([row()])))
    assert "\n1 video. Views 1,000," in md and "1 videos" not in md
    md = wr.to_markdown(wr.review(wr.parse_rows([row(), row()])))
    assert "\n2 videos. Views 2,000," in md
    assert "only 2 videos: direction only, not proof" in md
    md = wr.to_markdown(wr.review(wr.parse_rows([row()]), min_n=1))
    assert "fewer than 1 video behind the number" in md


def test_markdown_no_warnings_line():
    rows = [row(stayed_pct=str(50 + i)) for i in range(8)]
    md = wr.to_markdown(wr.review(wr.parse_rows(rows)))
    # weekday and slot have 8 videos too (all Monday 09:30), so nothing is small
    assert "None: every median rests on 8 or more videos." in md


def test_best_and_worst_do_not_overlap():
    rows = [row(title=f"v{i}", stayed_pct=str(50 + i)) for i in range(5)]
    res = wr.review(wr.parse_rows(rows))
    assert [v["title"] for v in res["best"]] == ["v4", "v3", "v2"] and res["worst"] == []
    rows = [row(title=f"v{i}", stayed_pct=str(50 + i)) for i in range(6)]
    assert [v["title"] for v in wr.review(wr.parse_rows(rows))["worst"]] == ["v0", "v1", "v2"]


# ------------------------------------------------------------------ CLI
def test_cli_prints_markdown(capsys):
    assert wr.main([str(EXAMPLE), "--week", "5-11 Jan 2026"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# Weekly review: 5-11 Jan 2026") and "**KEEP (direction only)**" in out


def test_cli_json(capsys):
    assert wr.main([str(EXAMPLE), "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["videos"] == 27 and data["min_n"] == 8


def test_cli_date_filter_and_out(tmp_path, capsys):
    out = tmp_path / "sub" / "review.md"
    assert wr.main([str(EXAMPLE), "--from", "2026-01-05", "--to", "2026-01-06", "--out", str(out)]) == 0
    msg = capsys.readouterr().out
    assert msg.startswith("9 videos, 3 series:") and str(out) in msg
    assert out.read_text(encoding="utf-8").startswith("# Weekly review: 2026-01-05 to 2026-01-06")


def test_cli_refuses_out_over_the_input(tmp_path, capsys):
    p = write_csv(tmp_path, HEADER + "A,S,en,2026-01-05,1,1,60,70,1\n")
    before = p.read_text(encoding="utf-8")
    assert wr.main([str(p), "--out", str(p)]) == 2
    assert "would overwrite the input" in capsys.readouterr().err
    assert p.read_text(encoding="utf-8") == before


@pytest.mark.parametrize("args, msg", [
    (["--from", "2026-13-01"], "--from"),
    (["--from", "2026-01-10", "--to", "2026-01-01"], "after --to"),
    (["--min-n", "0"], "min_n"),
])
def test_cli_bad_arguments_exit_2(args, msg, capsys):
    assert wr.main([str(EXAMPLE), *args]) == 2
    err = capsys.readouterr().err.splitlines()[-1]
    assert err.startswith("error: ") and msg in err


@pytest.mark.parametrize("text", [
    HEADER + "A,S,en,2026-01-05,lots,1,60,70,1\n",
    HEADER + "A,S,en,yesterday,1,1,60,70,1\n",
    "views,stayed_pct\n1,60\n",
])
def test_cli_bad_input_exits_2_without_traceback(tmp_path, capsys, text):
    assert wr.main([str(write_csv(tmp_path, text))]) == 2
    assert capsys.readouterr().err.splitlines()[-1].startswith("error: ")


def test_cli_missing_file_exits_2(tmp_path, capsys):
    assert wr.main([str(tmp_path / "nope.csv")]) == 2
    assert capsys.readouterr().err.startswith("error: ")
