"""Tests for videoengine.shorts_standard. Pure functions, no rendering."""
import json
from pathlib import Path

import pytest

from videoengine import shorts_standard as ss

ROOT = Path(__file__).resolve().parents[1]
STD = ss.load_standard(ROOT / "examples" / "shorts_standard.example.json")


def test_defaults_and_merge(tmp_path, monkeypatch):
    monkeypatch.delenv("VE_SHORTS_STANDARD", raising=False)
    d = ss.load_standard()
    assert d["tag_cap"] == 500 and list(d["languages"]) == ["en"]
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"languages": {"en": {"hook_max_words": 5}, "fr": {"hook_max_words": 10,
                 "spoken_cta": "Abonnez-vous.", "desc_cta": "Abonnez-vous."}}, "broad": {"x": ["y"]}}), encoding="utf-8")
    s = ss.load_standard(p)
    assert s["languages"]["en"]["hook_max_words"] == 5
    assert s["languages"]["en"]["spoken_cta"] == ss.DEFAULTS["languages"]["en"]["spoken_cta"]  # kept
    assert "fr" in s["languages"] and s["broad"]["x"] == ["y"] and "general" in s["broad"]
    monkeypatch.setenv("VE_SHORTS_STANDARD", str(p))
    assert ss.load_standard()["languages"]["en"]["hook_max_words"] == 5
    assert ss.DEFAULTS["languages"]["en"]["hook_max_words"] == 9  # defaults not mutated


def test_example_has_both_languages():
    assert set(STD["languages"]) == {"en", "hi"}


@pytest.mark.parametrize("hook,lang,ok", [
    ("Never paste these 3 things", "en", True),
    ("Money gone? Call this first", "en", True),
    ("one two three four five six seven eight nine", "en", True),
    ("one two three four five six seven eight nine ten", "en", False),
    ("MCP vs Function Calling", "en", False),
    ("Tea versus coffee", "en", False),
    ("Python vs. Rust", "en", False),
    ("Canvas tips for everyone", "en", True),   # "vs" inside a word is fine
    ("एक दो तीन चार पांच छह सात आठ नौ दस ग्यारह बारह", "hi", True),
    ("एक दो तीन चार पांच छह सात आठ नौ दस ग्यारह बारह तेरह", "hi", False),
])
def test_check_hook(hook, lang, ok):
    assert (ss.check_hook(hook, lang, STD) == []) is ok


def test_check_hook_empty_and_unknown_language():
    assert ss.check_hook("   ") == ["hook is empty"]
    with pytest.raises(KeyError, match="not in the standard"):
        ss.check_hook("hello", "de")


def test_spoken_cta_added_once():
    once = ss.with_spoken_cta("That is the whole trick.", "en", STD)
    assert once.endswith(STD["languages"]["en"]["spoken_cta"])
    assert ss.with_spoken_cta(once, "en", STD) == once


def test_desc_cta_goes_above_hashtags_once():
    cta = STD["languages"]["en"]["desc_cta"]
    d = ss.with_desc_cta("Line one.\n\n#shorts #tips", "en", STD)
    assert d == f"Line one.\n\n{cta}\n\n#shorts #tips"
    assert ss.with_desc_cta(d, "en", STD) == d
    assert ss.with_desc_cta("Just text.", "en", STD) == f"Just text.\n\n{cta}"
    assert ss.with_desc_cta("", "en", STD) == cta
    hi = ss.with_desc_cta("पहली पंक्ति।\n\n#शॉर्ट्स #टिप्स", "hi", STD)  # hashtags with vowel signs
    assert hi.split("\n\n")[1] == STD["languages"]["hi"]["desc_cta"]


def test_about_goes_above_cta_and_hashtags():
    cta = STD["languages"]["en"]["desc_cta"]
    about = STD["about"]["phone"]["en"]
    d = ss.with_about(f"Line one.\n\n{cta}\n\n#shorts", "phone", "en", STD)
    assert d.split("\n\n") == ["Line one.", about, cta, "#shorts"]
    assert ss.with_about(d, "phone", "en", STD) == d
    assert ss.with_about("x", "no-such-group", "en", STD) == "x"


def test_tag_cost_matches_studio_count():
    assert ss.tag_cost([]) == 0
    assert ss.tag_cost(["gk"]) == 2
    assert ss.tag_cost(["gk", "upi"]) == 2 + 3 + 1
    assert ss.tag_cost(["phone tips", "gk"]) == 10 + 2 + 1 + 2   # quotes on the spaced tag
    assert ss.tag_cost([" gk "]) == 2


def test_build_tags_order_dedupe_and_cap():
    specific = [f"spec{i}" for i in range(12)] + ["GK"]
    tags = ss.build_tags(specific, ["phone"], STD)
    assert tags[:8] == specific[:8]
    assert tags[8:12] == STD["broad"]["phone"]
    assert "GK" not in tags and "gk" in tags                    # case-insensitive dedupe
    assert ss.tag_cost(tags) <= 500
    long = [f"long specific phrase number {i}" for i in range(40)]
    capped = ss.build_tags(long, [], STD)
    assert ss.tag_cost(capped) <= 500 and len(capped) < 40
    assert ss.tag_cost(ss.build_tags(long, [], STD, cap=100)) <= 100


def test_check_tags():
    assert any("need at least 16" in p for p in ss.check_tags(["a"], STD))
    many = [f"tag{i}" for i in range(20)]
    assert ss.check_tags(many, STD) == []
    assert "duplicate tags" in ss.check_tags(many + ["TAG1"], STD)
    assert any("max 500" in p for p in ss.check_tags([f"a long tag phrase {i}" for i in range(30)], STD))
    assert "empty tag" in ss.check_tags(many + [" "], STD)


def test_cli(capsys):
    assert ss.main(["hook", "Never paste these 3 things"]) == 0
    assert ss.main(["hook", "MCP vs function calling"]) == 1
    assert ss.main(["--config", str(ROOT / "examples" / "shorts_standard.example.json"),
                    "tags", "upi fraud,upi scam", "--group", "scam"]) == 0
    out = capsys.readouterr().out
    assert "upi fraud, upi scam, online fraud" in out and "/500 chars" in out


def test_windows_line_endings():
    cta = STD["languages"]["en"]["desc_cta"]
    assert ss.with_desc_cta("Line one.\r\n\r\n#shorts", "en", STD) == f"Line one.\n\n{cta}\n\n#shorts"
