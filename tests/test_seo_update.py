"""Tests for videoengine.seo_update. Pure functions plus the CLI on the example inputs and temp folders."""
import json
from pathlib import Path

import pytest

from videoengine import seo_update as su
from videoengine.shorts_standard import tag_cost

ROOT = Path(__file__).resolve().parents[1]
VIDEOS = ROOT / "examples" / "seo_update" / "videos"
CHANGES_JSON = ROOT / "examples" / "seo_update" / "changes.example.json"
CHANGES_CSV = ROOT / "examples" / "seo_update" / "changes.example.csv"


def write_jobs(folder: Path, jobs, wrap=False, newline="\n"):
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"jobs": jobs} if wrap else jobs, ensure_ascii=False, indent=1)
    (folder / "jobs.json").write_bytes(text.replace("\n", newline).encode("utf-8"))


def job(vid, title="Old title", description="Old description.", tags=("alpha", "beta")):
    return {"id": vid, "file": f"{vid}.mp4", "title": title, "description": description, "tags": list(tags)}


# ------------------------------------------------------------------ example inputs
def test_example_json_diff():
    diff = su.build_diff(su.load_jobs(VIDEOS), su.load_changes(CHANGES_JSON))
    s = diff["summary"]
    assert s == {"videos_in_folder": 3, "changes_proposed": 3, "videos_changed": 3, "fields_changed": 5,
                 "unchanged": 0, "unknown_ids": 0, "issues": 0}
    v = diff["videos"]
    assert v["battery_tip_en"]["folder"] == "battery_tip"
    assert set(v["battery_tip_en"]["fields"]) == {"title", "tags"}
    # same title proposed again: left out of the diff
    assert "title" not in v["password_tip_en"]["fields"]
    assert v["password_tip_en"]["fields"]["tags"]["added"] == ["password manager"]
    assert v["password_tip_en"]["fields"]["tags"]["removed"] == []
    assert v["password_tip_en"]["folder"] == "password_tip"


def test_example_csv_matches_json_for_the_same_rows():
    jobs = su.load_jobs(VIDEOS)
    from_csv = su.build_diff(jobs, su.load_changes(CHANGES_CSV))
    from_json = su.build_diff(jobs, su.load_changes(CHANGES_JSON))
    assert from_csv["videos"]["battery_tip_en"] == from_json["videos"]["battery_tip_en"]
    assert from_csv["videos"]["password_tip_en"] == from_json["videos"]["password_tip_en"]
    # empty CSV cells are "no change"
    assert set(from_csv["videos"]["password_tip_en"]["fields"]) == {"tags"}


# ------------------------------------------------------------------ normalising and unchanged fields
def test_unchanged_fields_and_videos_are_omitted(tmp_path):
    write_jobs(tmp_path / "a", [job("v1"), job("v2")])
    changes = {"v1": {"title": "  Old title  ", "description": "Old description.\r\n", "tags": [" alpha", "beta", ""]},
               "v2": {"title": "New title here"}}
    diff = su.build_diff(su.load_jobs(tmp_path), {k: {f: su.NORM[f](x) for f, x in c.items()}
                                                  for k, c in changes.items()})
    assert list(diff["videos"]) == ["v2"]
    assert list(diff["videos"]["v2"]["fields"]) == ["title"]
    assert diff["summary"]["unchanged"] == 1


def test_crlf_in_jobs_and_changes_is_not_a_change(tmp_path):
    write_jobs(tmp_path / "a", [job("v1", description="Line one.\nLine two.\n\n#tag")], newline="\r\n")
    (tmp_path / "a" / "jobs.json").write_bytes(
        (tmp_path / "a" / "jobs.json").read_bytes().replace(b"\\n", b"\\r\\n"))
    csv_path = tmp_path / "changes.csv"
    csv_path.write_bytes(b'id,title,description,tags\r\nv1,,"Line one.\r\nLine two.\r\n\r\n#tag",\r\n')
    jobs = su.load_jobs(tmp_path)
    assert jobs["v1"]["description"] == "Line one.\nLine two.\n\n#tag"
    changes = su.load_changes(csv_path)
    assert changes["v1"] == {"description": "Line one.\nLine two.\n\n#tag"}
    assert su.build_diff(jobs, changes)["videos"] == {}


def test_crlf_csv_with_real_change(tmp_path):
    write_jobs(tmp_path / "a", [job("v1")])
    csv_path = tmp_path / "changes.csv"
    csv_path.write_bytes(b'id,title,description,tags,keyword\r\nv1,Alpha tips that work,,"alpha,gamma",alpha\r\n')
    diff = su.build_diff(su.load_jobs(tmp_path), su.load_changes(csv_path))
    f = diff["videos"]["v1"]["fields"]
    assert f["title"] == {"old": "Old title", "new": "Alpha tips that work"}
    assert f["tags"]["added"] == ["gamma"] and f["tags"]["removed"] == ["beta"]
    assert "description" not in f


def test_unicode_devanagari_titles(tmp_path):
    old = "फ़ोन की बैटरी जल्दी खत्म? #Shorts"
    new = "फ़ोन की बैटरी जल्दी खत्म? ये 3 settings बंद करें #Shorts"
    write_jobs(tmp_path / "hi", [job("v_hi", title=old, tags=["बैटरी टिप्स"])], wrap=True)
    changes = tmp_path / "changes.json"
    changes.write_text(json.dumps({"v_hi": {"title": new, "keyword": "बैटरी",
                                            "tags": ["बैटरी टिप्स", "फ़ोन टिप्स"]}}, ensure_ascii=False),
                       encoding="utf-8")
    diff = su.build_diff(su.load_jobs(tmp_path), su.load_changes(changes), no_question_titles=True)
    f = diff["videos"]["v_hi"]["fields"]
    assert f["title"] == {"old": old, "new": new}
    assert "issues" not in f["title"]
    assert f["tags"]["added"] == ["फ़ोन टिप्स"]
    # length is counted in characters, not bytes: 101 Devanagari letters is over, 100 is fine
    assert su.check_change("title", "क" * 100) == []
    assert su.check_change("title", "क" * 101) == ["101 characters (max 100)"]


def test_utf8_bom_files(tmp_path):
    folder = tmp_path / "a"
    folder.mkdir()
    (folder / "jobs.json").write_bytes(b"\xef\xbb\xbf" + json.dumps([job("v1")]).encode())
    (tmp_path / "c.csv").write_bytes(b"\xef\xbb\xbfid,title\nv1,A brand new title\n")
    diff = su.build_diff(su.load_jobs(tmp_path), su.load_changes(tmp_path / "c.csv"))
    assert diff["videos"]["v1"]["fields"]["title"]["new"] == "A brand new title"


# ------------------------------------------------------------------ missing fields and bad input
def test_missing_fields_in_jobs_are_null(tmp_path):
    write_jobs(tmp_path / "a", [{"id": "bare"}])
    jobs = su.load_jobs(tmp_path)
    assert jobs["bare"] == {"folder": "a", "title": None, "description": None, "tags": None}
    diff = su.build_diff(jobs, {"bare": {"title": "Alpha first", "tags": ["alpha"]}})
    f = diff["videos"]["bare"]["fields"]
    assert f["title"]["old"] is None and f["tags"]["old"] is None
    assert f["tags"]["added"] == ["alpha"] and f["tags"]["removed"] == []


def test_missing_and_null_fields_in_changes_mean_no_change(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps([{"id": "v1", "title": None, "tags": "a, b ,,c"}, {"id": "v2"}]), encoding="utf-8")
    assert su.load_changes(p) == {"v1": {"tags": ["a", "b", "c"]}, "v2": {}}


def test_unknown_ids_reported(tmp_path):
    write_jobs(tmp_path / "a", [job("v1")])
    diff = su.build_diff(su.load_jobs(tmp_path), {"nope": {"title": "x"}, "v1": {"title": "Old title"}})
    assert diff["unknown_ids"] == ["nope"]
    assert diff["summary"]["unknown_ids"] == 1 and diff["summary"]["unchanged"] == 1


@pytest.mark.parametrize("jobs,msg", [
    ([{"title": "no id"}], "has no id"),
    ({"other": []}, "expected a list"),
])
def test_bad_jobs_files(tmp_path, jobs, msg):
    write_jobs(tmp_path / "a", jobs)
    with pytest.raises(ValueError, match=msg):
        su.load_jobs(tmp_path)


def test_duplicate_id_across_folders(tmp_path):
    write_jobs(tmp_path / "a", [job("v1")])
    write_jobs(tmp_path / "b", [job("v1")])
    with pytest.raises(ValueError, match="duplicate id"):
        su.load_jobs(tmp_path)


def test_duplicate_or_bad_changes(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps([{"id": "v1"}, {"id": "v1"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate change"):
        su.load_changes(p)
    p.write_text(json.dumps({"v1": "just a string"}), encoding="utf-8")
    with pytest.raises(ValueError, match="expected an object"):
        su.load_changes(p)
    p.write_text(json.dumps([{"title": "no id"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="no id"):
        su.load_changes(p)


def test_missing_folder():
    with pytest.raises(FileNotFoundError):
        su.load_jobs(ROOT / "no_such_folder")


# ------------------------------------------------------------------ checks
def test_title_checks():
    assert su.check_change("title", "") == ["empty"]
    assert "all caps" in su.check_change("title", "STOP DOING THIS")
    assert "contains < or >" in su.check_change("title", "a <b> title")
    assert su.check_change("title", "Alpha tips", banned=["alpha"]) == ["banned word: alpha"]


def test_keyword_first_rule():
    late = "x" * 61 + " alpha"
    assert su.check_change("title", "Alpha tips that work", keyword="alpha") == []
    assert su.check_change("title", late, keyword="alpha") == ["keyword 'alpha' is not in the first 60 characters"]
    assert su.check_change("title", "Alpha tips") == []
    assert su.check_change("title", "Alpha tips", require_keyword=True) == ["no keyword given for the title change"]


def test_question_only_rule():
    assert su.is_question_only("Phone battery dies fast? #Shorts")
    assert su.is_question_only("Why does this happen??")
    assert su.is_question_only("फ़ोन की बैटरी जल्दी खत्म?")
    assert not su.is_question_only("Phone battery dies fast? Turn off these 3 settings #Shorts")
    assert not su.is_question_only("Battery tip: why does it drain?")
    assert not su.is_question_only("Turn off these 3 settings #Shorts")
    # optional: off by default
    assert su.check_change("title", "Phone battery dies fast? #Shorts") == []
    assert su.check_change("title", "Phone battery dies fast? #Shorts", no_question_titles=True) == [
        "question-only title: add the keyword or a promise after the question"]


def test_description_checks():
    assert su.check_change("description", "fine") == []
    assert su.check_change("description", "a" * 5001) == ["5001 characters (max 5000)"]
    assert su.check_change("description", "see <here>") == ["contains < or >"]


def test_tags_use_the_studio_count():
    # 50 tags of "ab cd" cost 5 + 2 (quotes) each plus 49 commas = 399; 70 tags = 559, over the cap
    ok = [f"t{i:02d} x" for i in range(50)]
    over = [f"t{i:02d} x" for i in range(70)]
    assert tag_cost(ok) <= 500 < tag_cost(over)
    assert su.check_change("tags", ok) == []
    assert su.check_change("tags", over) == [f"tags {tag_cost(over)} chars as Studio counts them (max 500)"]
    assert su.check_change("tags", ["a", "A"]) == ["duplicate tags"]
    assert su.check_change("tags", ["a"], min_tags=3)[0].startswith("1 tags (need at least 3")


def test_issues_land_in_the_diff(tmp_path):
    write_jobs(tmp_path / "a", [job("v1")])
    diff = su.build_diff(su.load_jobs(tmp_path), {"v1": {"title": "WHY?", "tags": ["a", "a"]}},
                         no_question_titles=True)
    f = diff["videos"]["v1"]["fields"]
    assert "all caps" in f["title"]["issues"] and any("question-only" in i for i in f["title"]["issues"])
    assert f["tags"]["issues"] == ["duplicate tags"]
    assert diff["summary"]["issues"] == 3


# ------------------------------------------------------------------ CLI: writes only the diff
def test_cli_writes_diff_and_leaves_inputs_alone(tmp_path, capsys):
    folder = tmp_path / "videos"
    write_jobs(folder / "a", [job("v1")])
    (folder / "a" / "v1.mp4").write_bytes(b"not really a video")
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    changes = tmp_path / "c.json"
    changes.write_text(json.dumps({"v1": {"title": "Alpha tips that work", "keyword": "alpha"}}), encoding="utf-8")
    out = tmp_path / "out" / "diff.json"
    assert su.main([str(folder), str(changes), "--out", str(out)]) == 0
    assert "1 videos, 1 fields changed" in capsys.readouterr().out
    assert json.loads(out.read_text(encoding="utf-8"))["videos"]["v1"]["fields"]["title"]["new"] == \
        "Alpha tips that work"
    assert {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()} == before


def test_cli_exit_code_on_issues_and_unknown_ids(tmp_path, capsys):
    write_jobs(tmp_path / "v" / "a", [job("v1")])
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"v1": {"title": "Is it?"}}), encoding="utf-8")
    assert su.main([str(tmp_path / "v"), str(bad)]) == 0
    capsys.readouterr()
    assert su.main([str(tmp_path / "v"), str(bad), "--no-question-titles"]) == 1
    printed = json.loads(capsys.readouterr().out)
    assert printed["summary"]["issues"] == 1
    unknown = tmp_path / "unknown.json"
    unknown.write_text(json.dumps({"ghost": {"title": "Fine title"}}), encoding="utf-8")
    assert su.main([str(tmp_path / "v"), str(unknown)]) == 1


def test_no_network_or_youtube_imports():
    src = (ROOT / "videoengine" / "seo_update.py").read_text(encoding="utf-8")
    imports = [ln.split()[1] for ln in src.splitlines() if ln.startswith(("import ", "from "))]
    for name in imports:
        assert name.split(".")[0] in {"__future__", "argparse", "csv", "json", "sys", "pathlib", "videoengine"}


# ------------------------------------------------------------------ review fixes: strict input, safe --out
def test_unknown_fields_are_errors(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"v1": {"tittle": "New"}}), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown field.*tittle"):
        su.load_changes(p)
    c = tmp_path / "c.csv"
    c.write_text("id,Title,Tags\nv1,New title,a\n", encoding="utf-8")
    with pytest.raises(ValueError, match="unknown field.*Tags, Title"):
        su.load_changes(c)
    c.write_text("video,title\nv1,New title\n", encoding="utf-8")
    with pytest.raises(ValueError, match="needs an id column"):
        su.load_changes(c)


def test_csv_error_line_counts_multiline_cells(tmp_path):
    c = tmp_path / "c.csv"
    c.write_bytes(b'id,description\r\nv1,"one\r\ntwo\r\nthree"\r\nv1,again\r\n')
    with pytest.raises(ValueError, match="line 5: duplicate change"):
        su.load_changes(c)


def test_emptied_tags_and_comma_tags_are_flagged():
    assert su.check_change("tags", []) == ["all tags removed"]
    assert su.check_change("tags", ["a,b", "c"]) == ["tag contains a comma (Studio splits it into two tags)"]


@pytest.mark.parametrize("target", ["jobs", "changes", "inside"])
def test_cli_refuses_out_over_an_input(tmp_path, capsys, target):
    folder = tmp_path / "videos"
    write_jobs(folder / "a", [job("v1")])
    changes = tmp_path / "c.json"
    changes.write_text(json.dumps({"v1": {"title": "Alpha tips that work"}}), encoding="utf-8")
    out = {"jobs": folder / "a" / "jobs.json", "changes": changes, "inside": folder / "diff.json"}[target]
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert su.main([str(folder), str(changes), "--out", str(out)]) == 2
    assert "would overwrite an input" in capsys.readouterr().err
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


def test_cli_bad_input_exits_2_without_traceback(tmp_path, capsys):
    write_jobs(tmp_path / "v" / "a", [job("v1")])
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert su.main([str(tmp_path / "v"), str(bad)]) == 2
    assert capsys.readouterr().err.startswith("error: ")
    assert su.main([str(tmp_path / "missing"), str(bad)]) == 2
