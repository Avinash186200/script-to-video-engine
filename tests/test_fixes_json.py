"""Tests for videoengine.fixes_json. Exact-once rules, format keeping, backups and the CLI, on temp copies."""
import json
import shutil
from pathlib import Path

import pytest

from videoengine import fixes_json as fj

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "parallel_builders"


def job(vid, description="Line one.\n\n#alpha #beta", tags=("one", "two", "three"), **extra):
    return {"id": vid, "file": f"{vid}.mp4", "description": description, "tags": list(tags), **extra}


def write_jobs(folder: Path, jobs, indent=2, newline="\n", bom=False, wrap=False, ensure_ascii=False,
               final_newline=True):
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"jobs": jobs} if wrap else jobs, ensure_ascii=ensure_ascii, indent=indent)
    text += "\n" if final_newline else ""
    raw = text.replace("\n", newline).encode("utf-8")
    path = folder / "jobs.json"
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + raw)
    return path


def fix(vid, field, old, new, why=""):
    return fj.Fix(vid, field, old, new, why)


# ------------------------------------------------------------------ the example review
def test_example_review_applies_cleanly(tmp_path):
    shutil.copytree(EXAMPLE / "videos", tmp_path / "videos")
    fixes = fj.load_fixes(EXAMPLE / "review.example.md")
    assert [(f.id, f.field) for f in fixes] == [("tip_07_hi", "description"), ("tip_07_hi", "description"),
                                                ("tip_07_en", "tags")]
    results, unknown = fj.apply_all(tmp_path / "videos", fixes, write=True, tag="audit")
    assert unknown == [] and len(results) == 1
    r = results[0]
    assert r.written and not r.failed and len(r.applied) == 3
    jobs = {j["id"]: j for j in json.loads(r.path.read_text(encoding="utf-8"))}
    assert "साफ़ करें" in jobs["tip_07_hi"]["description"]
    assert jobs["tip_07_hi"]["description"].endswith("#QuickTips #Shorts")
    assert "phone storage" not in jobs["tip_07_en"]["tags"]
    # the original is kept next to it
    assert r.backup.read_bytes() == (EXAMPLE / "videos" / "tip_07" / "jobs.json").read_bytes()


def test_example_files_are_in_the_written_layout():
    assert fj.round_trips(fj.read_jobs_file(EXAMPLE / "videos" / "tip_07" / "jobs.json"))


def test_applying_the_same_review_twice_fails_the_second_time(tmp_path):
    shutil.copytree(EXAMPLE / "videos", tmp_path / "videos")
    fixes = fj.load_fixes(EXAMPLE / "review.example.md")
    fj.apply_all(tmp_path / "videos", fixes, write=True, tag="a")
    after = (tmp_path / "videos" / "tip_07" / "jobs.json").read_bytes()
    results, _ = fj.apply_all(tmp_path / "videos", fixes, write=True, tag="b")
    assert all(why.startswith("old ") for _, why in results[0].failed) and len(results[0].failed) == 3
    assert not results[0].written
    assert (tmp_path / "videos" / "tip_07" / "jobs.json").read_bytes() == after
    assert not (tmp_path / "videos" / "tip_07" / "jobs.json.before_b").exists()


# ------------------------------------------------------------------ exact-once rules
def test_text_fix_needs_exactly_one_match():
    j = job("v", description="the cat and the cat")
    assert fj.apply_fix(j, fix("v", "description", "the cat", "a dog")) == "old text found 2 times (need exactly 1)"
    assert fj.apply_fix(j, fix("v", "description", "bird", "x")) == "old text found 0 times (need exactly 1)"
    assert j["description"] == "the cat and the cat"
    assert fj.apply_fix(j, fix("v", "description", "and the cat", "and a dog")) == ""
    assert j["description"] == "the cat and a dog"


def test_list_fix_replaces_or_removes_one_element():
    j = job("v", tags=["a", "b", "c"])
    assert fj.apply_fix(j, fix("v", "tags", "b", "B")) == ""
    assert j["tags"] == ["a", "B", "c"]
    assert fj.apply_fix(j, fix("v", "tags", "c", "")) == ""
    assert j["tags"] == ["a", "B"]
    assert fj.apply_fix(j, fix("v", "tags", "a", "B")) == "new element 'B' is already in the list"
    assert fj.apply_fix(j, fix("v", "tags", "zz", "y")).startswith("old element found 0 times")
    # a substring of an element is not an element
    assert fj.apply_fix(job("v", tags=["phone storage full"]), fix("v", "tags", "phone storage", "")) \
        .startswith("old element found 0 times")


def test_protected_missing_and_wrong_type_fields():
    j = job("v", audit_marker="PENDING", views=3)
    assert "protected" in fj.apply_fix(j, fix("v", "audit_marker", "PENDING", "OK"))
    assert "protected" in fj.apply_fix(j, fix("v", "file", "v.mp4", "w.mp4"))
    assert fj.apply_fix(j, fix("v", "title", "x", "y")) == "field 'title' not in job"
    assert "int" in fj.apply_fix(j, fix("v", "views", "3", "4"))
    # the default fields stay protected even with an empty list; a list only adds fields
    assert "protected" in fj.apply_fix(j, fix("v", "audit_marker", "PENDING", "OK"), protected=())
    assert "protected" in fj.apply_fix(j, fix("v", "id", "v", "w"), protected=())
    c = job("v", captions="v.srt", cover="v.jpg", note="draft")
    assert "protected" in fj.apply_fix(c, fix("v", "captions", "v.srt", "w.srt"), protected=())
    assert "protected" in fj.apply_fix(c, fix("v", "cover", "v.jpg", "w.jpg"), protected=("note",))
    assert "protected" in fj.apply_fix(c, fix("v", "note", "draft", "final"), protected=("note",))
    assert fj.apply_fix(c, fix("v", "note", "draft", "final")) == ""


def test_cli_protect_only_adds_to_the_protected_fields(tmp_path, capsys):
    path = write_jobs(tmp_path / "a", [job("v1", captions="v1.srt", note="draft")])
    fixes = tmp_path / "f.json"
    fixes.write_text(json.dumps([["v1", "id", "v1", "v2"], ["v1", "file", "v1.mp4", "x.mp4"]]), encoding="utf-8")
    assert fj.main([str(tmp_path / "a"), str(fixes), "--protect", "", "--write", "--tag", "t"]) == 1
    assert capsys.readouterr().out.count("is protected") == 2
    assert json.loads(path.read_text(encoding="utf-8"))[0]["id"] == "v1"
    fixes.write_text(json.dumps([["v1", "note", "draft", "final"]]), encoding="utf-8")
    assert fj.main([str(tmp_path / "a"), str(fixes), "--protect", "note"]) == 1
    assert "'note' is protected" in capsys.readouterr().out
    # --protect adds to the defaults: captions and cover stay protected
    fixes.write_text(json.dumps([["v1", "captions", "v1.srt", "v1_new.srt"]]), encoding="utf-8")
    assert fj.main([str(tmp_path / "a"), str(fixes), "--protect", "note"]) == 1
    assert "'captions' is protected" in capsys.readouterr().out
    write_jobs(tmp_path / "a", [job("v1", cover="v1.jpg")])
    fixes.write_text(json.dumps([["v1", "cover", "v1.jpg", "v2.jpg"]]), encoding="utf-8")
    assert fj.main([str(tmp_path / "a"), str(fixes), "--protect", "note", "--write", "--tag", "t"]) == 1
    assert "'cover' is protected" in capsys.readouterr().out
    assert json.loads(path.read_text(encoding="utf-8"))[0]["cover"] == "v1.jpg"
    # an unprotected field still applies
    write_jobs(tmp_path / "a", [job("v1", note="draft")])
    fixes.write_text(json.dumps([["v1", "description", "Line one.", "Line 1."]]), encoding="utf-8")
    assert fj.main([str(tmp_path / "a"), str(fixes), "--protect", "note"]) == 0


def test_a_replacement_that_recreates_old_is_refused():
    j = job("v", description="aab")
    assert fj.apply_fix(j, fix("v", "description", "ab", "b")).startswith("not idempotent")
    assert j["description"] == "aab"
    # new text that contains old is the already-applied rule's case, not this one
    j = job("v", description="x ab y")
    assert fj.apply_fix(j, fix("v", "description", "ab", "abc")) == ""


def test_overlapping_matches_count_as_more_than_one():
    assert fj.count_overlapping("aaa", "aa") == 2
    assert fj.count_overlapping("abcabc", "abc") == 2
    assert fj.count_overlapping("abc", "x") == 0
    j = job("v", description="aaa")
    assert fj.apply_fix(j, fix("v", "description", "aa", "b")) == "old text found 2 times (need exactly 1)"
    assert j["description"] == "aaa"


def test_a_fix_that_wraps_its_old_text_is_not_applied_twice():
    j = job("v", description="Free up storage today.")
    f = fix("v", "description", "storage", "phone storage")
    assert fj.apply_fix(j, f) == ""
    assert j["description"] == "Free up phone storage today."
    assert fj.apply_fix(j, f) == "already applied: the new text is already in the field"
    assert j["description"] == "Free up phone storage today."


def test_prepending_hashtags_before_the_tail_is_not_applied_twice(tmp_path):
    path = write_jobs(tmp_path / "a", [job("v1", description="One idea.\n\n#PhoneTips #Shorts")])
    fixes = [fix("v1", "description", "#Shorts", "#StorageFull #FreeUpSpace #Shorts")]
    first, _ = fj.apply_all(tmp_path, fixes, write=True, tag="a")
    assert first[0].written
    after = path.read_bytes()
    assert json.loads(after)[0]["description"].endswith("#PhoneTips #StorageFull #FreeUpSpace #Shorts")
    second, _ = fj.apply_all(tmp_path, fixes, write=True, tag="b")
    assert second[0].failed[0][1].startswith("already applied") and not second[0].written
    assert path.read_bytes() == after


def test_one_failed_fix_means_the_file_is_not_written(tmp_path):
    path = write_jobs(tmp_path / "a", [job("v1"), job("v2")])
    before = path.read_bytes()
    r = fj.apply_to_file(path, [fix("v1", "description", "Line one.", "Line 1."),
                                fix("v2", "description", "missing", "x")], write=True, tag="t")
    assert len(r.applied) == 1 and len(r.failed) == 1 and not r.written
    assert path.read_bytes() == before
    assert not path.with_name("jobs.json.before_t").exists()


def test_fixes_on_one_field_apply_in_order(tmp_path):
    path = write_jobs(tmp_path / "a", [job("v1")])
    r = fj.apply_to_file(path, [fix("v1", "description", "one", "two"), fix("v1", "description", "two", "three")],
                         write=True, tag="t")
    assert r.written
    assert json.loads(path.read_text(encoding="utf-8"))[0]["description"].startswith("Line three.")


# ------------------------------------------------------------------ format keeping
@pytest.mark.parametrize("kw", [
    {}, {"indent": 4}, {"indent": "\t"}, {"newline": "\r\n"}, {"bom": True}, {"wrap": True},
    {"ensure_ascii": True}, {"final_newline": False}, {"indent": None},
])
def test_write_keeps_the_file_format(tmp_path, kw):
    jobs = [job("v1", description="फ़ोन की storage\n\n#a #b"), job("v2")]
    path = write_jobs(tmp_path / "a", jobs, **kw)
    r = fj.apply_to_file(path, [fix("v2", "description", "Line one.", "Line 1.")], write=True, tag="t")
    assert r.written and not r.refused
    jobs[1]["description"] = jobs[1]["description"].replace("Line one.", "Line 1.")
    expected = write_jobs(tmp_path / "b", jobs, **kw).read_bytes()
    assert path.read_bytes() == expected


# Hand-written bytes, not made with json.dumps, so the format check does not test json.dumps against itself.
BOM_CRLF_BEFORE = (b'\xef\xbb\xbf[\r\n  {\r\n    "id": "v1",\r\n    "description": "Line one.",\r\n'
                   b'    "tags": [\r\n      "a"\r\n    ]\r\n  }\r\n]\r\n')
BOM_CRLF_AFTER = (b'\xef\xbb\xbf[\r\n  {\r\n    "id": "v1",\r\n    "description": "Line 1.",\r\n'
                  b'    "tags": [\r\n      "a"\r\n    ]\r\n  }\r\n]\r\n')
INDENT4_BEFORE = ('{\n    "jobs": [\n        {\n            "id": "v1",\n'
                  '            "description": "फ़ोन की storage भरी है।",\n            "tags": []\n        }\n    ]\n}\n'
                  ).encode("utf-8")
INDENT4_AFTER = ('{\n    "jobs": [\n        {\n            "id": "v1",\n'
                 '            "description": "फ़ोन की storage भर गई है।",\n            "tags": []\n        }\n    ]\n}\n'
                 ).encode("utf-8")
ESCAPED_BEFORE = b'[\n  {\n    "id": "v1",\n    "title": "\\u092b\\u093c\\u094b\\u0928 tips"\n  }\n]'
ESCAPED_AFTER = b'[\n  {\n    "id": "v1",\n    "title": "\\u092b\\u093c\\u094b\\u0928 tricks"\n  }\n]'


@pytest.mark.parametrize("before, after, f", [
    (BOM_CRLF_BEFORE, BOM_CRLF_AFTER, fix("v1", "description", "one", "1")),
    (INDENT4_BEFORE, INDENT4_AFTER, fix("v1", "description", "भरी है", "भर गई है")),
    (ESCAPED_BEFORE, ESCAPED_AFTER, fix("v1", "title", "tips", "tricks")),
], ids=["bom-crlf", "indent-4-utf8", "escapes-no-final-newline"])
def test_write_matches_hand_written_bytes(tmp_path, before, after, f):
    path = tmp_path / "jobs.json"
    path.write_bytes(before)
    r = fj.apply_to_file(path, [f], write=True, tag="t")
    assert r.written and not r.refused, r
    assert path.read_bytes() == after
    assert path.with_name("jobs.json.before_t").read_bytes() == before


def test_a_file_in_another_layout_is_refused_unless_allowed(tmp_path):
    folder = tmp_path / "a"
    folder.mkdir()
    path = folder / "jobs.json"
    path.write_text('[\n  {"id": "v1", "description": "Line one.", "tags": ["x"]}\n]\n', encoding="utf-8")
    before = path.read_bytes()
    r = fj.apply_to_file(path, [fix("v1", "description", "one", "1")], write=True, tag="t")
    assert r.refused and not r.written and path.read_bytes() == before
    r = fj.apply_to_file(path, [fix("v1", "description", "one", "1")], write=True, tag="t", allow_reformat=True)
    assert r.written and json.loads(path.read_text(encoding="utf-8"))[0]["description"] == "Line 1."


def test_backup_is_made_once_and_never_overwritten(tmp_path):
    path = write_jobs(tmp_path / "a", [job("v1")])
    original = path.read_bytes()
    fj.apply_to_file(path, [fix("v1", "description", "one", "two")], write=True, tag="t")
    fj.apply_to_file(path, [fix("v1", "description", "two", "three")], write=True, tag="t")
    assert path.with_name("jobs.json.before_t").read_bytes() == original


def test_write_needs_a_safe_tag(tmp_path):
    path = write_jobs(tmp_path / "a", [job("v1")])
    for tag in ("", "../x", "a b"):
        with pytest.raises(ValueError, match="--tag"):
            fj.apply_to_file(path, [fix("v1", "description", "one", "two")], write=True, tag=tag)


def test_dry_run_writes_nothing(tmp_path):
    path = write_jobs(tmp_path / "a", [job("v1")])
    before = path.read_bytes()
    r = fj.apply_to_file(path, [fix("v1", "description", "one", "two")])
    assert r.applied and not r.written and path.read_bytes() == before
    assert list(path.parent.iterdir()) == [path]


# ------------------------------------------------------------------ reading fixes
def test_fix_formats_object_list_and_rows(tmp_path):
    p = tmp_path / "f.json"
    p.write_text(json.dumps([{"id": "v", "field": "title", "old": "a", "new": "b"},
                             ["v", "tags", "x", "", "drop it"]]), encoding="utf-8")
    fixes = fj.load_fixes(p)
    assert fixes == [fix("v", "title", "a", "b"), fix("v", "tags", "x", "", "drop it")]


@pytest.mark.parametrize("data, message", [
    ({"fixes": [{"id": "v", "field": "t", "old": "", "new": "x"}]}, "'old' is empty"),
    ({"fixes": [{"id": "v", "field": "t", "old": "a", "new": "x", "colour": 1}]}, "unknown key"),
    ({"fixes": [{"id": "v", "field": "t", "old": "a", "new": 3}]}, "'new' must be a string"),
    ({"fixes": [["v", "t", "a"]]}, "a fix row needs"),
    ({"fix": []}, "expected"),
    ("nope", "expected a list"),
])
def test_bad_fixes_are_rejected(tmp_path, data, message):
    p = tmp_path / "f.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        fj.load_fixes(p)


def test_markdown_review_reads_every_json_block_in_order(tmp_path):
    p = tmp_path / "r.md"
    p.write_text('# Review\n\n```json\n{"fixes": [["a", "title", "x", "y"]]}\n```\n\ntext\n\n'
                 '```python\nprint(1)\n```\n\n```json\n[["b", "title", "x", "y"]]\n```\n', encoding="utf-8")
    assert [f.id for f in fj.load_fixes(p)] == ["a", "b"]
    p.write_text("# Review\n\nno fixes here\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no ```json block"):
        fj.load_fixes(p)
    p.write_text("```json\n{broken\n```\n", encoding="utf-8")
    with pytest.raises(ValueError, match="block 1 does not parse"):
        fj.load_fixes(p)


def test_unknown_ids_and_duplicate_ids(tmp_path):
    write_jobs(tmp_path / "a", [job("v1")])
    results, unknown = fj.apply_all(tmp_path, [fix("ghost", "description", "x", "y")])
    assert results == [] and [f.id for f in unknown] == ["ghost"]
    write_jobs(tmp_path / "b", [job("v1")])
    with pytest.raises(ValueError, match="duplicate id"):
        fj.find_jobs(tmp_path)


# ------------------------------------------------------------------ CLI
def test_cli_dry_run_write_and_exit_codes(tmp_path, capsys):
    shutil.copytree(EXAMPLE / "videos", tmp_path / "videos")
    review = str(EXAMPLE / "review.example.md")
    folder = str(tmp_path / "videos")
    assert fj.main([folder, review]) == 0
    assert "3 fixes: 3 apply, 0 fail; 0 files written (dry run)" in capsys.readouterr().out
    assert fj.main([folder, review, "--write"]) == 2
    assert "--tag" in capsys.readouterr().err
    assert fj.main([folder, review, "--write", "--tag", "audit"]) == 0
    assert "1 file written (written)" in capsys.readouterr().out
    assert fj.main([folder, review]) == 1
    assert "NOT WRITTEN" in capsys.readouterr().out
    assert fj.main([str(tmp_path / "nowhere"), review]) == 2
