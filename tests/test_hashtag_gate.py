"""Tests for videoengine.hashtag_gate. The hashtag line rules, the tag rules, config loading and the CLI."""
import json
from pathlib import Path

import pytest

from videoengine import hashtag_gate as hg

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "parallel_builders"
CFG = hg.load_gate(EXAMPLE / "gate.example.json")
TAGS = [f"tag number {n}" for n in range(16)]


def line(n=21, tail=("#Shorts",)):
    return [f"#Topic{chr(65 + i // 26)}{chr(65 + i % 26)}" for i in range(n - len(tail))] + list(tail)


def job(hashtags=None, body="One idea, said simply.", tags=None):
    hashtags = line() if hashtags is None else hashtags
    return {"id": "v", "description": f"{body}\n\n{' '.join(hashtags)}", "tags": list(TAGS if tags is None else tags)}


# ------------------------------------------------------------------ the example
def test_example_folder_fails_only_the_short_hindi_line():
    results = hg.gate_folder(EXAMPLE / "videos", CFG)
    assert results == {"tip_07_en": [], "tip_07_hi": ["3 hashtags (need 20-30)"]}


def test_a_passing_job_has_no_problems():
    assert hg.check_job(job(), CFG) == []


# ------------------------------------------------------------------ finding the line
def test_hashtag_line_is_the_last_paragraph():
    assert hg.hashtag_line("Text.\n\n#a1b #c2d") == ["#a1b", "#c2d"]
    assert hg.hashtag_line("Text.\r\n\r\n#a1b #c2d\r\n") == ["#a1b", "#c2d"]
    assert hg.hashtag_line("#a1b #c2d\n\nMore text after.") is None
    assert hg.hashtag_line("Text with #inline hashtags.") is None
    assert hg.hashtag_line("") is None


def test_no_line_or_text_after_it_fails():
    assert hg.check_job({"id": "v", "description": "No hashtags.", "tags": TAGS}, CFG) == \
        ["no hashtag line at the end of the description"]
    d = job()
    d["description"] += "\n\nSubscribe for more."
    assert "no hashtag line at the end of the description" in hg.check_job(d, CFG)
    assert "no hashtag line at the end of the description" in hg.check_job({"id": "v", "tags": TAGS}, CFG)


# ------------------------------------------------------------------ hashtag rules
@pytest.mark.parametrize("n, ok", [(19, False), (20, True), (30, True), (31, False)])
def test_count_limits(n, ok):
    probs = hg.check_hashtags(line(n), CFG)
    assert (probs == []) is ok
    if not ok:
        assert probs == [f"{n} hashtags (need 20-30)"]


def test_length_characters_digits_duplicates_and_tail():
    tags = line()
    tags[0] = "#" + "x" * 27
    tags[1] = "#ab"
    tags[2] = "#2026"
    tags[3] = "#Phone-Tips"
    tags[4] = tags[5].lower()
    probs = hg.check_hashtags(tags, CFG)
    assert f"{tags[0]}: 27 characters (need 3-26)" in probs
    assert "#ab: 2 characters (need 3-26)" in probs
    assert "#2026: only digits" in probs
    assert "#Phone-Tips: only letters, digits and _ after the #, with at least one letter or digit" in probs
    assert any(p.startswith("duplicate hashtags:") for p in probs)
    assert hg.check_hashtags(line()[:-1] + ["#Extra"], CFG)[-1] == "line must end with #Shorts"


def test_non_latin_hashtags_pass():
    tags = line()
    tags[0], tags[1] = "#फ़ोनटिप्स", "#जानकारी"
    assert hg.check_hashtags(tags, CFG) == []


def test_hindi_hashtags_with_zero_width_joiners_pass():
    tags = line()
    tags[0] = "#\u0915\u094d\u200d\u0937\u0947\u0924\u094d\u0930"   # Devanagari with a zero-width joiner
    tags[1] = "#\u0930\u094d\u200c\u092f\u093e\u0924\u094d\u0930\u093e"   # with a zero-width non-joiner
    assert hg.check_hashtags(tags, CFG) == []
    tags[2] = "#Phone\u200bTips"   # a zero-width space is still not allowed
    assert hg.check_hashtags(tags, CFG) == [f"{tags[2]}: only letters, digits and _ after the #, with at least one letter or digit"]


@pytest.mark.parametrize("body", ["\u200d\u200d\u200d", "\u200c\u200d\u200c", "___", "\u200d_\u0947"])
def test_a_hashtag_with_no_letter_or_digit_fails(body):
    tags = line()
    tags[0] = "#" + body
    assert hg.check_hashtags(tags, CFG) == [
        f"{tags[0]}: only letters, digits and _ after the #, with at least one letter or digit"]


def test_a_hindi_hashtag_with_a_joiner_still_passes():
    tags = line()
    tags[0] = "#\u0939\u093f\u0902\u0926\u0940\u200d\u0936\u0949\u0930\u094d\u091f\u094d\u0938"
    assert hg.check_hashtags(tags, CFG) == []


def test_banned_words_match_inside_a_hashtag_case_insensitively():
    tags = line()
    tags[0] = "#ExampleBrandOffer"
    assert hg.check_hashtags(tags, CFG) == ["#ExampleBrandOffer: banned word 'examplebrand'"]


def test_tail_of_two_and_no_tail():
    cfg = {**CFG, "tail": ["#OneUsefulThing", "#Shorts"]}
    assert hg.check_hashtags(line(22, tail=("#OneUsefulThing", "#Shorts")), cfg) == []
    assert hg.check_hashtags(line(22, tail=("#Shorts", "#OneUsefulThing")), cfg)[-1].startswith("line must end")
    assert hg.check_hashtags(line(21, tail=()), {**CFG, "tail": []}) == []


# ------------------------------------------------------------------ tags
def test_tag_rules():
    assert hg.check_job(job(tags=TAGS[:15]), CFG) == [
        "tags: 15 tags (need at least 16; fill toward the cap with build_tags)"]
    many = [f"t{n}" for n in range(26)]
    assert hg.check_job(job(tags=many), CFG) == ["tags: 26 tags (max 25)"]
    long_tags = ["x" * 40 for _ in range(15)] + ["phone tip"]
    assert any("chars as Studio counts them" in p for p in hg.check_job(job(tags=long_tags), CFG))
    assert hg.check_job(job(tags=TAGS + [TAGS[0].upper()]), CFG) == ["tags: duplicate tags"]
    assert hg.check_job({"id": "v", "description": job()["description"]}, CFG) == \
        ["tags missing or not a list of text"]


# ------------------------------------------------------------------ config
def test_config_overrides_and_unknown_keys(tmp_path):
    p = tmp_path / "g.json"
    p.write_text(json.dumps({"min_hashtags": 3, "banned": ["Brand", " "]}), encoding="utf-8")
    cfg = hg.load_gate(p)
    assert cfg["min_hashtags"] == 3 and cfg["max_hashtags"] == 30 and cfg["banned"] == ["brand"]
    p.write_text(json.dumps({"min_hashtag": 3}), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown key"):
        hg.load_gate(p)
    assert hg.load_gate() == {**hg.DEFAULTS, "banned": []}


@pytest.mark.parametrize("data, message", [
    ({"banned": "acme"}, "banned must be a list of strings"),
    ({"banned": ["ok", 3]}, "banned must be a list of strings"),
    ({"min_hashtags": "20"}, "min_hashtags must be a whole number"),
    ({"max_len": 26.5}, "max_len must be a whole number"),
    ({"min_tags": True}, "min_tags must be a whole number"),
    ({"tag_cap": -1}, "tag_cap must be a whole number of 0 or more"),
    ({"min_hashtags": 31}, "min_hashtags \\(31\\) is more than max_hashtags \\(30\\)"),
    ({"tail": "#Shorts"}, "tail must be a list of strings"),
    ({"tail": ["Shorts"]}, "tail entries must be hashtags"),
])
def test_config_types_are_checked(tmp_path, data, message):
    p = tmp_path / "g.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        hg.load_gate(p)


def test_cli_exits_2_on_a_bad_config(tmp_path, capsys):
    p = tmp_path / "g.json"
    p.write_text(json.dumps({"min_hashtags": "20"}), encoding="utf-8")
    assert hg.main([str(EXAMPLE / "videos"), "--config", str(p)]) == 2
    assert "min_hashtags must be a whole number" in capsys.readouterr().err


# ------------------------------------------------------------------ CLI
def test_cli_exit_codes(tmp_path, capsys):
    folder, cfg = str(EXAMPLE / "videos"), str(EXAMPLE / "gate.example.json")
    assert hg.main([folder, "--config", cfg]) == 1
    out = capsys.readouterr().out
    assert "FAIL  tip_07_hi" in out and "2 jobs: 1 pass, 1 fail" in out
    assert hg.main([folder, "--config", cfg, "--only", "tip_07_en"]) == 0
    assert "1 job: 1 pass, 0 fail" in capsys.readouterr().out
    assert hg.main([folder, "--only", "ghost"]) == 2
    assert "no job with id ghost" in capsys.readouterr().err
    assert hg.main([str(tmp_path / "missing")]) == 2
