"""Tests for videoengine.shared_files. Append-only and time-only edits, refusals, backups and the CLI."""
from pathlib import Path

import pytest

from videoengine import shared_files as sf
from videoengine.daily_cap import read_queue

ROOT = Path(__file__).resolve().parents[1]
QUEUE = (ROOT / "examples" / "upload_queue.example.csv").read_bytes().replace(b"\r\n", b"\n")


@pytest.fixture
def queue(tmp_path):
    p = tmp_path / "queue.csv"
    p.write_bytes(QUEUE)
    return p


# ------------------------------------------------------------------ retime
def test_retime_changes_only_the_time_of_one_row(queue):
    old, backup = sf.retime(queue, "tip_07_en", "2026-01-06 12:30", "move")
    assert old == "2026-01-06 11:00"
    before, after = QUEUE.split(b"\n"), queue.read_bytes().split(b"\n")
    changed = [n for n, (a, b) in enumerate(zip(before, after)) if a != b]
    assert len(before) == len(after) and len(changed) == 1
    assert after[changed[0]] == b"2026-01-06 12:30,tip_07_en,en,general,"
    assert backup.read_bytes() == QUEUE
    # the queue still reads, with the rows in the same order
    assert [r.item for r in read_queue(queue)] == [r.item for r in read_queue(backup)]


def test_retime_keeps_position_when_the_new_time_sorts_elsewhere(queue):
    sf.retime(queue, "tip_01_en", "2026-01-09 09:30", "later")
    items = [line.split(",")[1] for line in queue.read_text(encoding="utf-8").splitlines()[1:]]
    assert items == [line.split(",")[1] for line in QUEUE.decode("utf-8").splitlines()[1:]]


@pytest.mark.parametrize("item, when, message", [
    ("ghost_en", "2026-01-07 09:30", "on 0 rows"),
    ("tip_07_en", "2026-1-7 9:30", "YYYY-MM-DD HH:MM"),
    ("tip_07_en", "2026-13-45 99:99", "YYYY-MM-DD HH:MM"),
    ("tip_07_en", "2026-02-30 09:30", "YYYY-MM-DD HH:MM"),
    ("tip_07_en", "2026-01-07 24:00", "YYYY-MM-DD HH:MM"),
    ("tip_07_en", "2026-01-06 11:00", "already at"),
    ("tip_07_en", "2026-01-06 09:30", "already used on row"),
])
def test_retime_refusals_write_nothing(queue, item, when, message):
    with pytest.raises(ValueError, match=message):
        sf.retime(queue, item, when, "t")
    assert queue.read_bytes() == QUEUE
    assert not queue.with_name("queue.csv.before_t").exists()


def test_retime_refuses_a_row_whose_own_time_is_not_real(queue):
    queue.write_bytes(QUEUE + b"2026-13-45 99:99,tip_09_en,en,general,\n")
    with pytest.raises(ValueError, match="does not start with a YYYY-MM-DD HH:MM time"):
        sf.retime(queue, "tip_09_en", "2026-01-09 09:30", "t")


def test_is_time():
    assert sf.is_time("2028-02-29 23:59")
    assert not sf.is_time("2026-02-29 10:00") and not sf.is_time("2026-01-07 9:30")


def test_retime_refuses_an_item_on_two_rows(queue):
    queue.write_bytes(QUEUE + b"2026-01-08 09:30,tip_07_en,en,general,again\n")
    with pytest.raises(ValueError, match="on 2 rows"):
        sf.retime(queue, "tip_07_en", "2026-01-09 09:30", "t")


def test_retime_matches_the_item_column_not_a_note(queue):
    queue.write_bytes(QUEUE + b'2026-01-08 09:30,tip_08_en,en,general,"after tip_07_en, same series"\n')
    old, _ = sf.retime(queue, "tip_07_en", "2026-01-06 12:30", "t")
    assert old == "2026-01-06 11:00"


def test_crlf_and_missing_final_newline_are_refused(queue):
    queue.write_bytes(QUEUE.replace(b"\n", b"\r\n"))
    with pytest.raises(ValueError, match="CR line endings"):
        sf.retime(queue, "tip_07_en", "2026-01-06 12:30", "t")
    queue.write_bytes(QUEUE.rstrip(b"\n"))
    with pytest.raises(ValueError, match="no newline"):
        sf.append_lines(queue, ["2026-01-07 09:30,tip_08_en,en,general,"], "t")


# ------------------------------------------------------------------ append
def test_append_adds_at_the_end_and_keeps_everything_above(queue):
    new = ["2026-01-06 19:30,tip_07_hi,hi,general,", "2026-01-07 09:30,tip_08_en,en,general,"]
    backup = sf.append_lines(queue, new, "add")
    assert queue.read_bytes() == QUEUE + ("\n".join(new) + "\n").encode("utf-8")
    assert backup.read_bytes() == QUEUE


@pytest.mark.parametrize("lines, message", [
    (["a\nb"], "not one non-empty line"),
    (["   "], "not one non-empty line"),
    (["2026-01-06 11:00,tip_07_en,en,general,"], "already in"),
    (["x,y", "x,y"], "given twice"),
])
def test_append_refusals_write_nothing(queue, lines, message):
    with pytest.raises(ValueError, match=message):
        sf.append_lines(queue, lines, "t")
    assert queue.read_bytes() == QUEUE


def test_backup_is_never_overwritten_and_tag_is_checked(queue):
    sf.append_lines(queue, ["x,first"], "same")
    sf.append_lines(queue, ["x,second"], "same")
    assert queue.with_name("queue.csv.before_same").read_bytes() == QUEUE
    with pytest.raises(ValueError, match="tag"):
        sf.append_lines(queue, ["x,third"], "../up")


def test_utf8_text_is_kept(tmp_path):
    p = tmp_path / "log.md"
    p.write_bytes("# लॉग\n".encode("utf-8"))
    sf.append_lines(p, ["- tip_07 staged, जाँच बाकी"], "log")
    assert p.read_text(encoding="utf-8") == "# लॉग\n- tip_07 staged, जाँच बाकी\n"


# ------------------------------------------------------------------ CLI
def test_cli(queue, capsys):
    assert sf.main(["retime", str(queue), "tip_07_en", "2026-01-06 12:30", "--tag", "m"]) == 0
    assert "tip_07_en: 2026-01-06 11:00 -> 2026-01-06 12:30" in capsys.readouterr().out
    assert sf.main(["append", str(queue), "2026-01-06 19:30,tip_07_hi,hi,general,", "--tag", "a"]) == 0
    assert "appended 1 line(s)" in capsys.readouterr().out
    assert sf.main(["retime", str(queue), "ghost", "2026-01-06 12:30", "--tag", "m"]) == 2
    assert "error:" in capsys.readouterr().err
