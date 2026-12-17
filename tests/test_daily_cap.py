"""Tests for videoengine.daily_cap. Pure functions plus the CLI on a temp copy of the example queue."""
import shutil
from collections import Counter
from pathlib import Path

import pytest

from videoengine import daily_cap as dc
from videoengine.daily_cap import Row

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "upload_queue.example.csv"
CAPS = {"en": 2, "hi": 2}
SLOTS = {"en": ["09:30", "11:00", "12:30"], "hi": ["18:30", "19:30", "20:30"]}
ORDER = ["news", "trend", "general", "swap"]


def by_item(rows):
    return {r.item: r.when for r in rows}


def test_example_queue():
    rows = dc.read_queue(EXAMPLE)
    moves = dc.schedule(rows, CAPS, SLOTS, ORDER, "2026-01-05")
    w = by_item(rows)
    assert w["old_tip_en"] == "2026-01-04 10:00"            # before start
    assert w["old_video_en"] == "2026-01-05 08:00"          # fixed
    # day 1 en: news and trend win, keeping their own (non-slot) times
    assert w["tip_04_en"] == "2026-01-05 15:30" and w["tip_05_en"] == "2026-01-05 16:30"
    # day 2 en: carried general rows (earlier original date) beat the day's own general rows
    assert w["tip_01_en"] == "2026-01-06 09:30" and w["tip_03_en"] == "2026-01-06 11:00"
    # day 3 en: the day-2 rows, then swap last
    assert w["tip_06_en"] == "2026-01-07 09:30" and w["tip_07_en"] == "2026-01-07 11:00"
    assert w["tip_02_en"] == "2026-01-08 09:30"
    # hi is under its cap: nothing moves
    assert w["tip_01_hi"] == "2026-01-05 18:30" and w["tip_03_hi"] == "2026-01-06 18:30"
    assert len(moves) == 5 and all(old != new for _, old, new in moves)
    counts = dc.per_day(rows, CAPS, "2026-01-05")
    assert max(counts.values()) <= 2


def test_cap_holds_and_no_double_booking():
    rows = [Row(f"2026-02-01 09:30", f"x{i}", "en", "general") for i in range(7)]
    dc.schedule(rows, {"en": 3}, {"en": ["09:30", "11:00", "12:30"]}, [], "2026-02-01")
    per = Counter(r.date for r in rows)
    assert per == {"2026-02-01": 3, "2026-02-02": 3, "2026-02-03": 1}
    assert len({r.when for r in rows}) == 7
    assert [r.item for r in sorted(rows, key=lambda r: r.when)] == [f"x{i}" for i in range(7)]  # queue order kept


def test_priority_and_unknown_class_last():
    rows = [Row("2026-02-01 09:30", "a", "en", "mystery"), Row("2026-02-01 11:00", "b", "en", "general"),
            Row("2026-02-01 12:30", "c", "en", "news")]
    dc.schedule(rows, {"en": 1}, {"en": ["09:30"]}, ORDER, "2026-02-01")
    assert by_item(rows) == {"c": "2026-02-01 12:30", "b": "2026-02-02 09:30", "a": "2026-02-03 09:30"}


def test_kept_row_keeps_own_time_and_moved_row_gets_slot():
    rows = [Row("2026-02-01 07:15", "a", "en", "news"), Row("2026-02-01 07:45", "b", "en", "news")]
    dc.schedule(rows, {"en": 1}, {"en": ["10:00"]}, ORDER, "2026-02-01")
    assert by_item(rows) == {"a": "2026-02-01 07:15", "b": "2026-02-02 10:00"}


def test_carry_skips_full_days_and_untouched_langs():
    rows = [Row("2026-02-01 09:30", "a", "en"), Row("2026-02-01 11:00", "b", "en"),
            Row("2026-02-02 09:30", "c", "en"), Row("2026-02-01 09:30", "d", "fr")]
    dc.schedule(rows, {"en": 1}, {"en": ["09:30", "11:00"]}, [], "2026-02-01")
    w = by_item(rows)
    assert w["a"] == "2026-02-01 09:30" and w["b"] == "2026-02-02 09:30" and w["c"] == "2026-02-03 09:30"
    assert w["d"] == "2026-02-01 09:30"


def test_empty_and_bad_config():
    assert dc.schedule([], {"en": 1}, {"en": ["09:30"]}, [], "2026-02-01") == []
    with pytest.raises(ValueError, match="slots"):
        dc.schedule([], {"en": 2}, {"en": ["09:30"]}, [], "2026-02-01")
    with pytest.raises(ValueError, match="at least 1"):
        dc.schedule([], {"en": 0}, {"en": []}, [], "2026-02-01")


def test_bad_when_is_reported(tmp_path):
    p = tmp_path / "q.csv"
    p.write_text("when,item,lang,class,note\n2026-02-01,x,en,,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="line 2"):
        dc.read_queue(p)


def test_cli_dry_run_then_write(tmp_path, capsys):
    q = tmp_path / "q.csv"
    shutil.copy(EXAMPLE, q)
    before = q.read_text(encoding="utf-8")
    args = [str(q), "--start", "2026-01-05", "--cap", "en=2", "--cap", "hi=2",
            "--slots", "en=09:30,11:00,12:30", "--slots", "hi=18:30,19:30,20:30", "--order", ",".join(ORDER)]
    assert dc.main(args) == 0
    assert "5 moved" in capsys.readouterr().out and q.read_text(encoding="utf-8") == before
    assert dc.main(args + ["--write"]) == 0
    rows = dc.read_queue(q)
    assert [r.when for r in rows] == sorted(r.when for r in rows)
    assert by_item(rows)["tip_02_en"] == "2026-01-08 09:30" and len(rows) == 12
    assert dc.main(args) == 0 and "0 moved" in capsys.readouterr().out   # idempotent
    with pytest.raises(SystemExit):
        dc.main([str(q)])


def test_unpadded_when_is_normalised(tmp_path):
    p = tmp_path / "q.csv"
    p.write_text("when,item,lang,class,note\n2026-1-5 9:30,a,en,,\n2026-01-05 11:00,b,en,,\n", encoding="utf-8")
    rows = dc.read_queue(p)
    assert rows[0].when == "2026-01-05 09:30"
    moves = dc.schedule(rows, {"en": 1}, {"en": ["09:30"]}, [], "2026-01-05")
    assert len(moves) == 1 and by_item(rows)["b"] == "2026-01-06 09:30"


def test_repeated_slots_count_once():
    with pytest.raises(ValueError, match="slots"):
        dc.schedule([], {"en": 2}, {"en": ["09:30", "09:30"]}, [], "2026-02-01")


def test_read_queue_accepts_an_excel_bom(tmp_path):
    p = tmp_path / "q.csv"
    p.write_bytes("\ufeffwhen,item,lang,class,note\n2026-01-05 9:30,tip_01_en,en,news,\n".encode("utf-8"))
    rows = dc.read_queue(p)
    assert [(r.when, r.item, r.cls) for r in rows] == [("2026-01-05 09:30", "tip_01_en", "news")]
