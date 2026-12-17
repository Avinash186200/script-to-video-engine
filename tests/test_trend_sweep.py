"""Tests for videoengine.trend_sweep. Pure functions plus the CLI on the example inputs and temp files."""
import csv
import datetime as dt
import io
import json
from pathlib import Path

import pytest

from videoengine import trend_sweep as ts

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples" / "trend_sweep"
CANDS_CSV = EX / "candidates.example.csv"
CANDS_JSON = EX / "candidates.example.json"
CONFIG = EX / "config.example.json"
TITLES = EX / "stock_titles.example.txt"
QUEUE = EX / "queue.example.csv"
JOBS = ROOT / "examples" / "seo_update" / "videos"
TODAY = dt.date(2026, 1, 5)
DOMAINS = ["example.gov", "regulator.example.org"]


def cfg(**over):
    return ts.load_config(data={"official_domains": DOMAINS, **over})


def cand(**over):
    row = {"id": "x1", "topic": "Portal opens for permit renewal", "event_date": None, "deadline": None,
           "source_url": "https://www.example.gov/notice", "search_suggest": False, "audience_fit": 0,
           "advice": False, "notes": ""}
    row.update(over)
    return row


def example_args(*extra):
    return [str(CANDS_CSV), "--config", str(CONFIG), "--titles", str(TITLES), "--queue", str(QUEUE),
            "--today", "2026-01-05", *extra]


# ------------------------------------------------------------------ official-source rule
@pytest.mark.parametrize("url", [
    "https://example.gov/notice",
    "http://example.gov/notice",
    "https://news.example.gov/a/b?c=d",
    "https://a.b.example.gov/",
    "HTTPS://EXAMPLE.GOV/Notice",                 # scheme and host are case-insensitive
    "https://Example.Gov:8443/notice",            # a port is ignored
    "https://news.example.gov./x",                # trailing dot of a fully qualified name
    "https://example.gov\uff0e/notice",           # a full-width trailing dot counts as one dot
    "https://news\uff0eexample\u3002gov/",        # full-width and ideographic dots between labels
    "https://regulator.example.org/circular",
    "https://www.regulator.example.org/circular",
    "https://example.gov",                        # no path
])
def test_official_hosts(url):
    official, reason = ts.is_official(url, DOMAINS)
    assert official, reason


@pytest.mark.parametrize("url, why", [
    ("https://evil-example.gov/", "not an official domain"),                 # look-alike: no dot before the suffix
    ("https://notexample.gov/", "not an official domain"),
    ("https://example.gov.attacker.example/", "not an official domain"),    # allowed name as a prefix
    ("https://example.gov-attacker.example/", "not an official domain"),
    ("https://exampl.gov/", "not an official domain"),
    ("https://gov/", "not an official domain"),                             # a bare suffix of the allowed domain
    ("https://example.org/", "not an official domain"),                     # parent of regulator.example.org
    ("https://exаmple.gov/", "not an official domain"),                # Cyrillic a: IDNA-encodes to xn--
    ("https://example.gov@attacker.example/", "user part"),
    ("https://user:pw@example.gov/", "user part"),
    ("https://attacker.example\\@example.gov/", "backslash"),
    ("https://example.gov /x", "backslash, space"),
    ("example.gov/notice", "http:// or https://"),                         # missing scheme
    ("www.example.gov", "http:// or https://"),
    ("//example.gov/notice", "http:// or https://"),
    ("example.gov:443/notice", "http:// or https://"),                     # parses as scheme 'example.gov'
    ("ftp://example.gov/file", "http:// or https://"),
    ("javascript:alert(1)", "http:// or https://"),
    ("https://example.gov:notaport/", "cannot be parsed"),
    ("https://example..gov/", "bad host"),
    ("https://example.gov../", "bad host"),                                # only one trailing dot is dropped
    ("https://example.gov.../", "bad host"),
    ("https://example.gov\uff0e./", "bad host"),                          # full-width dot plus a dot: two
    ("https://", "http:// or https://"),
    ("", "no source URL"),
    ("https://[::1]/", "not an official domain"),
])
def test_unofficial_hosts(url, why):
    official, reason = ts.is_official(url, DOMAINS)
    assert not official
    assert why in reason


def test_idn_domains_match_in_either_form():
    domains = [ts.normalise_domain("Bücher.example")]
    assert domains == ["xn--bcher-kva.example"]
    assert ts.is_official("https://BÜCHER.example/x", domains)[0]
    assert ts.is_official("https://shop.xn--bcher-kva.example/", domains)[0]
    assert not ts.is_official("https://bucher.example/", domains)[0]


@pytest.mark.parametrize("bad", ["https://example.gov", "example.gov/", "*.example.gov", "example.gov:443", "",
                                 "a@example.gov", "example..gov"])
def test_config_rejects_domains_that_are_not_bare_hosts(bad):
    with pytest.raises(ValueError):
        ts.normalise_domain(bad)


# ------------------------------------------------------------------ config
def test_config_defaults_and_merge():
    c = cfg(weights={"official": 25})
    assert c["weights"]["official"] == 25
    assert c["weights"]["search_suggest"] == ts.DEFAULTS["weights"]["search_suggest"]   # merged, not replaced
    assert c["official_domains"] == DOMAINS
    assert "the" in c["stopwords"]


@pytest.mark.parametrize("data, msg", [
    ({}, "official_domains is empty"),
    ({"official_domains": "example.gov"}, "must be a list"),
    ({"official_domains": DOMAINS, "unofficial_cap": 60}, "unofficial_cap must be below"),
    ({"official_domains": DOMAINS, "move_min": 30}, "unofficial_cap must be below"),
    ({"official_domains": DOMAINS, "duplicate_threshold": 0}, "duplicate_threshold"),
    ({"official_domains": DOMAINS, "duplicate_threshold": "high"}, "must be a finite number"),
    ({"official_domains": DOMAINS, "weights": {"urgency": [[7, 20], [3, 30]]}}, "sorted"),
    ({"official_domains": DOMAINS, "weights": {"urgency": [["3", 30]]}}, "finite numbers"),
    ({"official_domains": DOMAINS, "weights": {"urgency": []}}, "non-empty"),
    ({"official_domains": DOMAINS, "weights": {"urgency": [[3, -10]]}}, "points >= 0"),
    ({"official_domains": DOMAINS, "weights": {"urgency": [[3, float("inf")]]}}, "finite numbers"),
    ({"official_domains": DOMAINS, "weights": {"search_suggest": float("nan")}}, "finite number >= 0"),
    ({"official_domains": DOMAINS, "build_min": float("inf")}, "finite number"),
    ({"official_domains": DOMAINS, "stopwords": ["the", 3]}, "list of strings"),
    ({"official_domains": DOMAINS, "stopwords": "the"}, "list of strings"),
    ({"official_domains": [None]}, "bare host"),
    ({"official_domains": [7]}, "bare host"),
    ({"official_domains": ["gov"]}, "top-level"),
    ({"official_domains": ["gov."]}, "top-level"),
    ({"official_domains": ["192.0.2.10"]}, "IP address"),
    ({"official_domains": ["[2001:db8::1]"]}, "bare host"),
    ({"official_domains": DOMAINS, "weights": {"official": -5}}, ">= 0"),
    ({"official_domains": DOMAINS, "weights": {"oficial": 5}}, "unknown weight"),
    ({"official_domains": DOMAINS, "treshold": 1}, "unknown key"),
])
def test_config_errors(data, msg):
    with pytest.raises(ValueError, match=msg):
        ts.load_config(data=data)


def test_example_config_loads():
    c = ts.load_config(CONFIG)
    assert "weather.example.net" in c["official_domains"]


# ------------------------------------------------------------------ dates and urgency
def test_days_left_uses_the_nearest_upcoming_date():
    assert ts.days_left(cand(event_date=dt.date(2026, 1, 9), deadline=dt.date(2026, 1, 7)), TODAY) == (2, False)
    # one date passed, one still ahead: not passed
    assert ts.days_left(cand(event_date=dt.date(2026, 1, 1), deadline=dt.date(2026, 1, 8)), TODAY) == (3, False)
    assert ts.days_left(cand(event_date=TODAY), TODAY) == (0, False)
    assert ts.days_left(cand(event_date=dt.date(2026, 1, 4)), TODAY) == (None, True)
    assert ts.days_left(cand(), TODAY) == (None, False)          # evergreen


@pytest.mark.parametrize("days, points", [(0, 35), (1, 35), (2, 30), (3, 30), (4, 20), (7, 20), (8, 10),
                                          (14, 10), (15, 5), (30, 5), (31, 0), (None, 0)])
def test_urgency_steps(days, points):
    assert ts.urgency_points(days, ts.DEFAULTS["weights"]["urgency"]) == points


# ------------------------------------------------------------------ duplicates
def test_tokens_normalise():
    assert ts.tokens("Exam RESULTS out: where to check #Shorts") == {"exam", "result", "out", "where", "check"}
    assert ts.tokens("Glass class") == {"glass", "class"}                    # 'ss' is not a plural
    assert ts.tokens("बैटरी टिप्स") == \
        {"बैटरी", "टिप्स"}  # Devanagari words stay whole


def test_similarity():
    a, b = ts.tokens("Exam result date where to check"), ts.tokens("Exam results: where to check them safely")
    assert ts.similarity(a, b) == pytest.approx(4 / 5)
    assert ts.similarity({"fog"}, {"fog", "train", "delay"}) == 1.0          # one-word topic, one shared word
    assert ts.similarity({"fog", "flight"}, {"fog", "train", "delay"}) == 0.0  # only one shared word of two
    assert ts.similarity(set(), {"x"}) == 0.0


def test_best_match_reports_the_closest_stock_item():
    stock = [{"id": "s1", "title": "Exam date announced", "source": "a.txt"},
             {"id": "s2", "title": "Exam result: where to check", "source": "b.txt"},
             {"id": "s3", "title": "Fog delays trains", "source": "b.txt"}]
    m = ts.best_match("Exam results out, where to check them", stock, cfg())
    assert (m["id"], m["source"], m["similarity"]) == ("s2", "b.txt", 1.0)
    assert ts.best_match("Library opening hours", stock, cfg()) is None
    assert ts.best_match("Exam results out, where to check them", stock, cfg(duplicate_threshold=1.0))["id"] == "s2"


def test_threshold_is_configurable():
    stock = [{"id": "s1", "title": "Heat wave tomorrow: keep a room cool", "source": "a"}]
    topic = "Heat wave warning for the weekend"
    assert ts.best_match(topic, stock, cfg()) is None                       # 2 of 4 = 0.5
    assert ts.best_match(topic, stock, cfg(duplicate_threshold=0.5))["id"] == "s1"


def test_every_stock_source_counts():
    """The topic is in the second series only: checking one series would miss it."""
    stock = ts.load_titles(TITLES) + ts.load_jobs_titles(JOBS)
    row = ts.score(cand(topic="Phone battery dies fast", event_date=dt.date(2026, 1, 6), search_suggest=True,
                        audience_fit=3), cfg(), TODAY, stock)
    assert row["match"]["id"] == "battery_tip_en"
    assert row["decision"] == "MOVE"


# ------------------------------------------------------------------ scoring and decisions
def test_breakdown_for_an_official_new_topic():
    row = ts.score(cand(event_date=dt.date(2026, 1, 8), search_suggest=True, audience_fit=2), cfg(), TODAY, [])
    assert row["parts"] == {"urgency": 30, "official": 15, "search": 20, "audience": 20}
    assert (row["raw"], row["capped"], row["duplicate_penalty"], row["score"]) == (85, 85, 0, 85)
    assert row["decision"] == "BUILD"
    assert row["days_left"] == 3


def test_unofficial_source_is_capped_and_never_built():
    row = ts.score(cand(source_url="https://news.example.com/a", event_date=dt.date(2026, 1, 6),
                        search_suggest=True, audience_fit=3), cfg(), TODAY, [])
    assert row["raw"] == 85 and row["capped"] == 40 and row["score"] == 40
    assert row["decision"] == "SKIP"
    assert any("capped at 40" in r for r in row["reasons"])


def test_unofficial_duplicate_is_not_moved():
    stock = [{"id": "s1", "title": "Portal opens for permit renewal", "source": "a"}]
    row = ts.score(cand(source_url="https://blog.example.net/p", event_date=dt.date(2026, 1, 6),
                        search_suggest=True, audience_fit=3), cfg(), TODAY, stock)
    assert row["match"]["id"] == "s1"
    assert row["decision"] == "SKIP"
    assert row["score"] == 0                                               # 40 capped - 50, floored at 0


def test_duplicate_is_moved_not_rebuilt():
    stock = [{"id": "s1", "title": "Permit renewal portal opens", "source": "a"}]
    row = ts.score(cand(event_date=dt.date(2026, 1, 7), search_suggest=True, audience_fit=2), cfg(), TODAY, stock)
    assert row["decision"] == "MOVE"
    assert (row["capped"], row["duplicate_penalty"], row["score"]) == (85, 50, 35)
    assert any("pull s1 forward to air on or before 2026-01-07" in r for r in row["reasons"])


def test_weak_duplicate_is_skipped():
    stock = [{"id": "s1", "title": "Permit renewal portal opens", "source": "a"}]
    row = ts.score(cand(), cfg(), TODAY, stock)                             # 15 points only
    assert row["decision"] == "SKIP"
    assert any("below move_min" in r for r in row["reasons"])


def test_advice_and_passed_dates_are_skipped_whatever_the_score():
    hot = dict(event_date=dt.date(2026, 1, 6), search_suggest=True, audience_fit=3)
    assert ts.score(cand(advice=True, **hot), cfg(), TODAY, [])["decision"] == "SKIP"
    past = ts.score(cand(event_date=dt.date(2026, 1, 4), search_suggest=True, audience_fit=3), cfg(), TODAY, [])
    assert past["decision"] == "SKIP" and "date has passed" in past["reasons"]


def test_build_threshold_boundary():
    row = ts.score(cand(search_suggest=True, audience_fit=2, event_date=dt.date(2026, 1, 30)), cfg(), TODAY, [])
    assert row["score"] == 60 and row["decision"] == "BUILD"                # 5 + 15 + 20 + 20, build_min 60
    assert ts.score(cand(search_suggest=True, audience_fit=2), cfg(), TODAY, [])["decision"] == "SKIP"   # 55


def test_custom_weights_change_the_breakdown():
    c = cfg(weights={"official": 40, "audience_per_point": 5, "urgency": [[2, 50]]})
    row = ts.score(cand(event_date=dt.date(2026, 1, 6), audience_fit=3), c, TODAY, [])
    assert row["parts"] == {"urgency": 50, "official": 40, "search": 0, "audience": 15}


# ------------------------------------------------------------------ example inputs
def test_example_sweep():
    result = ts.sweep(ts.load_candidates(CANDS_CSV), ts.load_config(CONFIG), TODAY, ts.load_titles(TITLES),
                      ts.load_queue(QUEUE))
    s = result["summary"]
    assert (s["candidates"], s["BUILD"], s["MOVE"], s["SKIP"], s["stock_titles"], s["timely_flags"]) == \
        (7, 1, 1, 5, 6, 2)
    by_id = {r["id"]: r for r in result["rows"]}
    assert {k: r["decision"] for k, r in by_id.items()} == {
        "c1": "MOVE", "c2": "BUILD", "c3": "SKIP", "c4": "SKIP", "c5": "SKIP", "c6": "SKIP", "c7": "SKIP"}
    assert by_id["c1"]["match"]["id"] == "tip_06_en"
    assert not by_id["c4"]["official"]                                      # look-alike host in the example
    # ranked: BUILD, then MOVE, then SKIP by score
    assert [r["id"] for r in result["rows"]][:2] == ["c2", "c1"]
    assert [r["rank"] for r in result["rows"]] == list(range(1, 8))
    flags = {f["item"]: f for f in result["timely_flags"]}
    assert flags["tip_06_en"]["from"] == "candidate c1" and flags["tip_06_en"]["days_late"] == 2
    assert flags["quiz_02_en"]["from"] == "queue note"
    assert "tip_07_en" not in flags                                         # same day as its event: fine
    assert "tip_01_en" not in flags                                         # before today: ignored


def test_example_csv_and_json_agree():
    assert ts.load_candidates(CANDS_CSV) == ts.load_candidates(CANDS_JSON)


# ------------------------------------------------------------------ reading candidates
def write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_csv_defaults_and_bom(tmp_path):
    p = tmp_path / "c.csv"
    p.write_bytes("﻿topic,source_url\nPortal opens,https://example.gov/\nSecond topic,\n".encode("utf-8"))
    rows = ts.load_candidates(p)
    assert [r["id"] for r in rows] == ["c1", "c2"]
    assert rows[0]["search_suggest"] is False and rows[0]["audience_fit"] == 0 and rows[0]["event_date"] is None


@pytest.mark.parametrize("text, msg", [
    ("topic,tittle\nA,b\n", "unknown field"),
    ("id,title\nx,A\n", "needs a topic column"),
    ("topic,event_date\nA,2026-13-01\n", "event_date must be YYYY-MM-DD"),
    ("topic,event_date\nA,5 Jan 2026\n", "event_date must be YYYY-MM-DD"),
    ("topic,deadline\nA,2026-1-5\n", "deadline must be YYYY-MM-DD"),
    ("topic,audience_fit\nA,4\n", "audience_fit"),
    ("topic,audience_fit\nA,high\n", "audience_fit"),
    ("topic,search_suggest\nA,maybe\n", "search_suggest must be yes or no"),
    ("topic\n\" \"\n", "topic is empty"),
    ("id,topic\nx,A\nx,B\n", "duplicate id"),
])
def test_bad_csv(tmp_path, text, msg):
    with pytest.raises(ValueError, match=msg):
        ts.load_candidates(write(tmp_path / "c.csv", text))


@pytest.mark.parametrize("data, msg", [
    ({"topic": "A"}, "expected a list"),
    (["A"], "expected an object"),
    ([{"topic": "A", "audience_fit": True}], "audience_fit"),
    ([{"topic": "A", "extra": 1}], "unknown field"),
])
def test_bad_json(tmp_path, data, msg):
    with pytest.raises(ValueError, match=msg):
        ts.load_candidates(write(tmp_path / "c.json", json.dumps(data)))


def test_titles_file_formats(tmp_path):
    p = write(tmp_path / "t.txt", "# comment\n\nid_1\tFirst title\nA title without an id\n")
    assert ts.load_titles(p) == [{"id": "id_1", "title": "First title", "source": "t.txt"},
                                 {"id": "t.txt:4", "title": "A title without an id", "source": "t.txt"}]


# ------------------------------------------------------------------ timely check
def test_timely_check_bad_note_date(tmp_path):
    q = write(tmp_path / "q.csv", "when,item,lang,class,note\n2026-01-09 11:00,x,en,news,event=2026-02-30\n")
    with pytest.raises(ValueError, match="bad event date"):
        ts.sweep([], cfg(), TODAY, [], ts.load_queue(q))


def test_timely_check_event_colon_and_case(tmp_path):
    q = write(tmp_path / "q.csv", "when,item,lang,class,note\n2026-01-09 11:00,x,en,news,Event: 2026-01-08\n")
    flags = ts.sweep([], cfg(), TODAY, [], ts.load_queue(q))["timely_flags"]
    assert [(f["item"], f["days_late"]) for f in flags] == [("x", 1)]


# ------------------------------------------------------------------ output
def test_markdown_escapes_pipes_and_newlines():
    result = ts.sweep([cand(topic="A | B\nC")], cfg(), TODAY, [])
    md = ts.to_markdown(result)
    row = [line for line in md.splitlines() if line.startswith("| 1 |")][0]
    assert "A \\| B C" in row
    assert "duplicates NOT checked" in md
    assert "No queued item airs after its event." in md


def test_csv_output_has_the_breakdown():
    result = ts.sweep([cand(event_date=dt.date(2026, 1, 8), search_suggest=True, audience_fit=2)], cfg(), TODAY, [])
    rows = list(csv.DictReader(io.StringIO(ts.to_csv(result))))
    assert list(rows[0]) == ts.COLUMNS
    assert (rows[0]["urgency"], rows[0]["official_pts"], rows[0]["search_pts"], rows[0]["audience_pts"],
            rows[0]["score"], rows[0]["decision"]) == ("30", "15", "20", "20", "85", "BUILD")


# ------------------------------------------------------------------ CLI
def test_cli_example_prints_markdown_and_exits_1_on_timely_flags(capsys):
    assert ts.main(example_args()) == 1
    out = capsys.readouterr().out
    assert out.startswith("# Trend sweep, 2026-01-05")
    assert "**BUILD**" in out and "**MOVE**" in out
    assert "| tip_06_en | 2026-01-09 11:00 | 2026-01-07 | 2 | candidate c1 |" in out


def test_cli_exit_0_without_flags(capsys):
    assert ts.main([str(CANDS_JSON), "--config", str(CONFIG), "--titles", str(TITLES), "--jobs", str(JOBS),
                    "--today", "2026-01-05", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["stock_sources"] == {"stock_titles.example.txt": 6, "videos": 3}


def test_cli_warns_without_stock(capsys):
    assert ts.main([str(CANDS_CSV), "--config", str(CONFIG), "--today", "2026-01-05"]) == 0
    assert "no candidate was checked against the stock" in capsys.readouterr().err


def test_cli_writes_out_and_leaves_inputs_alone(tmp_path, capsys):
    before = {p: p.read_bytes() for p in EX.rglob("*") if p.is_file()}
    out = tmp_path / "out" / "sweep.csv"
    assert ts.main(example_args("--format", "csv", "--out", str(out))) == 1
    assert "1 BUILD, 1 MOVE, 5 SKIP; 2 timely flags" in capsys.readouterr().out
    assert out.read_text(encoding="utf-8").startswith(",".join(ts.COLUMNS))
    assert {p: p.read_bytes() for p in EX.rglob("*") if p.is_file()} == before


@pytest.mark.parametrize("target", ["candidates", "config", "titles", "queue", "jobs_file", "inside_jobs", "jobs"])
def test_cli_refuses_out_over_an_input(tmp_path, capsys, target):
    files = {}
    for name in ("candidates", "config", "titles", "queue"):
        src = {"candidates": CANDS_CSV, "config": CONFIG, "titles": TITLES, "queue": QUEUE}[name]
        files[name] = tmp_path / src.name
        files[name].write_bytes(src.read_bytes())
    jobs = tmp_path / "videos" / "a"
    jobs.mkdir(parents=True)
    (jobs / "jobs.json").write_text(json.dumps([{"id": "v1", "title": "Old title"}]), encoding="utf-8")
    out = {**files, "jobs_file": jobs / "jobs.json", "inside_jobs": tmp_path / "videos" / "sweep.md",
           "jobs": tmp_path / "videos"}[target]
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    args = [str(files["candidates"]), "--config", str(files["config"]), "--titles", str(files["titles"]),
            "--queue", str(files["queue"]), "--jobs", str(tmp_path / "videos"), "--out", str(out)]
    assert ts.main(args) == 2
    assert "would overwrite an input" in capsys.readouterr().err
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


@pytest.mark.parametrize("case", ["bad_json", "missing", "bad_config", "bad_today", "bad_queue", "bad_field"])
def test_cli_bad_input_exits_2_without_traceback(tmp_path, capsys, case):
    cands, conf, queue = str(CANDS_CSV), str(CONFIG), None
    today = "2026-01-05"
    if case == "bad_json":
        cands = str(write(tmp_path / "c.json", "{not json"))
    elif case == "missing":
        cands = str(tmp_path / "nope.csv")
    elif case == "bad_config":
        conf = str(write(tmp_path / "cfg.json", json.dumps({"official_domains": ["https://example.gov/"]})))
    elif case == "bad_today":
        today = "05/01/2026"
    elif case == "bad_queue":
        queue = str(write(tmp_path / "q.csv", "when,item,lang,class,note\ntomorrow,x,en,news,\n"))
    elif case == "bad_field":
        cands = str(write(tmp_path / "c.csv", "topic,sorce_url\nA,https://example.gov/\n"))
    args = [cands, "--config", conf, "--today", today] + (["--queue", queue] if queue else [])
    assert ts.main(args) == 2
    assert capsys.readouterr().err.splitlines()[-1].startswith("error: ")


# ------------------------------------------------------------------ audit fixes
def test_config_file_with_nan_exits_2(tmp_path, capsys):
    conf = write(tmp_path / "cfg.json", '{"official_domains": ["example.gov"], "move_min": NaN}')
    assert ts.main([str(CANDS_CSV), "--config", str(conf), "--today", "2026-01-05"]) == 2
    assert "finite number" in capsys.readouterr().err


def test_one_word_stock_title_matches_on_one_shared_word():
    stock = [{"id": "w1", "title": "Weather", "source": "a"}]
    assert ts.best_match("Weather warning for the hills", stock, cfg())["id"] == "w1"


def test_timely_check_uses_the_earliest_event_and_falls_back_to_the_deadline(tmp_path):
    stock = [{"id": "s1", "title": "Permit renewal portal opens", "source": "a"},
             {"id": "s2", "title": "Fog delays trains tonight", "source": "a"}]
    cands = [cand(id="late", event_date=dt.date(2026, 1, 12)),
             cand(id="early", event_date=dt.date(2026, 1, 8)),
             cand(id="later", event_date=dt.date(2026, 1, 10)),
             cand(id="dl", topic="Fog delays trains", deadline=dt.date(2026, 1, 7))]
    q = write(tmp_path / "q.csv", "when,item,lang,class,note\n2026-01-09 11:00,s1,en,news,\n"
                                  "2026-01-09 12:00,s2,en,news,\n")
    flags = {f["item"]: f for f in ts.sweep(cands, cfg(), TODAY, stock, ts.load_queue(q))["timely_flags"]}
    assert (flags["s1"]["event_date"], flags["s1"]["from"]) == ("2026-01-08", "candidate early")
    assert (flags["s2"]["event_date"], flags["s2"]["from"]) == ("2026-01-07", "candidate dl")


@pytest.mark.parametrize("event, deadline, shown, days", [
    (dt.date(2026, 1, 3), dt.date(2026, 1, 9), "2026-01-09", "4"),    # event passed: the deadline is counted
    (dt.date(2026, 1, 9), dt.date(2026, 1, 7), "2026-01-07", "2"),    # the nearer of two upcoming dates
    (dt.date(2026, 1, 2), dt.date(2026, 1, 3), "2026-01-03", "-"),    # all passed: the latest one
    (None, None, "-", "-"),
])
def test_markdown_date_column_is_the_date_days_left_used(event, deadline, shown, days):
    result = ts.sweep([cand(event_date=event, deadline=deadline)], cfg(), TODAY, [])
    row = [line for line in ts.to_markdown(result).splitlines() if line.startswith("| 1 |")][0]
    cells = [c.strip() for c in row.strip("|").split("|")]
    assert (cells[2], cells[3]) == (shown, days)
    assert result["rows"][0]["date_used"] == ("" if shown == "-" else shown)


def test_csv_neutralises_formulas_in_text_cells_only():
    stock = [{"id": "@s1", "title": "Permit renewal portal opens", "source": "a"}]
    rows = [cand(id="=x", topic="+Permit renewal portal opens", notes="-1 or @SUM(A1)",
                 source_url="=HYPERLINK(\"https://attacker.example\")", event_date=dt.date(2026, 1, 6),
                 search_suggest=True, audience_fit=3),
            cand(id="safe", topic="Plain topic", notes="\tTabbed")]
    out = list(csv.DictReader(io.StringIO(ts.to_csv(ts.sweep(rows, cfg(), TODAY, stock)))))
    first = [r for r in out if r["id"] == "'=x"][0]
    assert first["topic"] == "'+Permit renewal portal opens"
    assert first["notes"] == "'-1 or @SUM(A1)"
    assert first["source_url"].startswith("'=HYPERLINK")
    assert first["match"] == "'@s1 (1.0)"
    assert first["duplicate_penalty"] == "50" and first["score"] == "0"
    assert [r for r in out if r["id"] == "safe"][0]["notes"] == "'\tTabbed"


def test_csv_keeps_negative_numbers_as_numbers():
    assert ts._csv_safe("-5") == "'-5"                      # as text it would be neutralised
    row = {**ts.score(cand(), cfg(), TODAY, []), "rank": 1, "score": -5, "duplicate_penalty": -1}
    out = next(csv.DictReader(io.StringIO(ts.to_csv({"rows": [row]}))))
    assert (out["score"], out["duplicate_penalty"]) == ("-5", "-1")
