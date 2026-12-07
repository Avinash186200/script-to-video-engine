"""Shorts standard: the checks every new Short goes through before upload.

1. Hook first. The first spoken line is the hook, and it is short (a word limit per language). Use a warning or a
   "do this" hook ("Never paste these 3 things", "Lost your marksheet?"). Never an "X vs Y" hook: in our own
   retention data those were swiped away hardest.
2. One call to action, in two places only: spoken at the end of the close line, and one line in the description
   just above the hashtags.
3. Keywords. Tags fill toward YouTube Studio's 500-character limit, counted the way Studio counts it, best specific
   phrases first, then broad words, no duplicates. Broad words also go in one natural "about" sentence in the
   description, never a bare keyword list.

Every channel-specific string (call-to-action text, broad keyword groups, about sentences, word limits) is data.
Defaults are generic; override them with a JSON file (see ``examples/shorts_standard.example.json``):

    from videoengine.shorts_standard import load_standard, check_hook, build_tags
    std = load_standard("shorts_standard.json")
    check_hook("Never paste these 3 things", "en", std)   # -> []

    python -m videoengine.shorts_standard hook "MCP vs function calling" --lang en
    python -m videoengine.shorts_standard tags "upi fraud,upi scam" --group scam --config shorts_standard.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

DEFAULTS: dict = {
    "tag_cap": 500,          # YouTube Studio's limit, counted with tag_cost
    "min_tags": 16,
    "specific_first": 8,     # how many specific phrases go before the broad words
    "languages": {
        "en": {
            "hook_max_words": 9,
            "spoken_cta": "Subscribe for one useful thing a day.",
            "desc_cta": "New here? Subscribe for one useful thing a day.",
        },
    },
    "broad": {"general": ["general knowledge", "useful tips", "explained simply"]},
    "about": {},             # group -> {lang: one natural sentence with the broad words}
}

# "X vs Y" / "X versus Y" anywhere in the hook.
VS = re.compile(r"\b(vs\.?|versus)(?=\s|$)", re.I)


def load_standard(path: str | os.PathLike | None = None) -> dict:
    """Defaults, then the JSON file (``path``, else ``VE_SHORTS_STANDARD``) merged over them.

    ``languages``, ``broad`` and ``about`` are merged one level deep, so a file can add a language or a keyword
    group without repeating the defaults.
    """
    std = json.loads(json.dumps(DEFAULTS))
    p = path or os.environ.get("VE_SHORTS_STANDARD")
    if p:
        data = json.loads(Path(p).read_text(encoding="utf-8"))
        for key, val in data.items():
            if key in ("languages", "broad", "about") and isinstance(val, dict):
                for sub, v in val.items():
                    if key == "languages" and isinstance(v, dict):
                        std[key][sub] = {**std[key].get(sub, {}), **v}
                    else:
                        std[key][sub] = v
            else:
                std[key] = val
    return std


def _lang(std: dict, lang: str) -> dict:
    try:
        return std["languages"][lang]
    except KeyError:
        raise KeyError(f"language {lang!r} is not in the standard (have: {', '.join(std['languages'])})") from None


# ------------------------------------------------------------------ hook
def check_hook(hook: str, lang: str = "en", std: dict | None = None) -> list[str]:
    """Problems with a hook line; an empty list means it passes."""
    std = std or DEFAULTS
    out = []
    n = len(hook.split())
    lim = _lang(std, lang)["hook_max_words"]
    if n == 0:
        return ["hook is empty"]
    if n > lim:
        out.append(f"hook has {n} words (max {lim})")
    if VS.search(hook):
        out.append('"X vs Y" hook: use a warning or a "do this" hook instead')
    return out


# ------------------------------------------------------------------ call to action and about line
def _is_hashtag_para(p: str) -> bool:
    # A \w regex misses vowel signs in some scripts, so a hashtag line is one whose words all start with '#'.
    words = p.split()
    return bool(words) and all(w.startswith("#") for w in words)


def with_spoken_cta(close: str, lang: str = "en", std: dict | None = None) -> str:
    """The close line with the spoken call to action added once at its end."""
    cta = _lang(std or DEFAULTS, lang)["spoken_cta"]
    c = close.strip()
    return c if c.endswith(cta) else f"{c} {cta}".strip()


def with_desc_cta(desc: str, lang: str = "en", std: dict | None = None) -> str:
    """Description with the one call-to-action line just above the hashtag paragraph (or at the end)."""
    cta = _lang(std or DEFAULTS, lang)["desc_cta"]
    desc = desc.replace("\r\n", "\n")
    if cta in desc:
        return desc
    paras = desc.rstrip().split("\n\n") if desc.strip() else []
    if paras and _is_hashtag_para(paras[-1]):
        return "\n\n".join(paras[:-1] + [cta, paras[-1]])
    return "\n\n".join(paras + [cta])


def with_about(desc: str, group: str, lang: str = "en", std: dict | None = None) -> str:
    """Description with the group's about sentence placed above the call-to-action line and hashtags.

    Unchanged when the group has no about sentence for this language, or the sentence is already there.
    """
    std = std or DEFAULTS
    line = std.get("about", {}).get(group, {}).get(lang)
    desc = desc.replace("\r\n", "\n")
    if not line or line in desc:
        return desc
    ctas = {v.get("desc_cta") for v in std["languages"].values()}
    paras = desc.rstrip().split("\n\n") if desc.strip() else []
    i = len(paras)
    while i > 0 and (paras[i - 1] in ctas or _is_hashtag_para(paras[i - 1])):
        i -= 1
    return "\n\n".join(paras[:i] + [line] + paras[i:])


# ------------------------------------------------------------------ tags
def tag_cost(tags: list[str]) -> int:
    """Tag length as YouTube Studio counts it toward its 500-character limit.

    Measured in Studio: the characters of every tag, plus 1 per separating comma, plus 2 for each tag that
    contains a space (Studio wraps those in quotes).
    """
    tags = [t.strip() for t in tags]
    return sum(len(t) for t in tags) + max(len(tags) - 1, 0) + 2 * sum(1 for t in tags if " " in t)


def build_tags(specific: list[str], groups: list[str] | tuple = (), std: dict | None = None,
               cap: int | None = None) -> list[str]:
    """Best specific phrases first, then the broad words of ``groups`` (then ``general``), then the rest of the
    specific phrases, stopping at the cap. Case-insensitive dedupe; a tag that does not fit is skipped and smaller
    ones after it can still fill the space."""
    std = std or DEFAULTS
    cap = std["tag_cap"] if cap is None else cap
    k = std["specific_first"]
    broad: list[str] = []
    for g in [*groups, "general"]:
        broad += std["broad"].get(g, [])
    out, seen = [], set()
    for t in [*specific[:k], *broad, *specific[k:]]:
        t = t.strip()
        key = t.lower()
        if t and key not in seen and tag_cost(out + [t]) <= cap:
            out.append(t)
            seen.add(key)
    return out


def check_tags(tags: list[str], std: dict | None = None) -> list[str]:
    """Problems with a tag list: too few, over the Studio cap, duplicates, empty tags."""
    std = std or DEFAULTS
    out = []
    if len(tags) < std["min_tags"]:
        out.append(f"{len(tags)} tags (need at least {std['min_tags']}; fill toward the cap with build_tags)")
    cost = tag_cost(tags)
    if cost > std["tag_cap"]:
        out.append(f"tags {cost} chars as Studio counts them (max {std['tag_cap']})")
    if any(not t.strip() for t in tags):
        out.append("empty tag")
    keys = [t.strip().lower() for t in tags if t.strip()]
    if len(set(keys)) != len(keys):
        out.append("duplicate tags")
    return out


# ------------------------------------------------------------------ CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check a Short's hook and build its tags against the Shorts standard")
    ap.add_argument("--config", help="standard JSON (default: VE_SHORTS_STANDARD or built-in defaults)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("hook", help="check a hook line")
    h.add_argument("text")
    h.add_argument("--lang", default="en")
    t = sub.add_parser("tags", help="build tags from comma-separated specific phrases")
    t.add_argument("specific")
    t.add_argument("--group", action="append", default=[], help="broad keyword group (repeatable)")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # non-Latin tags on a Windows console
        sys.stdout.reconfigure(encoding="utf-8")
    std = load_standard(a.config)
    if a.cmd == "hook":
        probs = check_hook(a.text, a.lang, std)
        print("\n".join(probs) if probs else "OK")
        return 1 if probs else 0
    tags = build_tags([s for s in a.specific.split(",") if s.strip()], a.group, std)
    print(", ".join(tags))
    print(f"{len(tags)} tags, {tag_cost(tags)}/{std['tag_cap']} chars")
    for p in check_tags(tags, std):
        print("warning:", p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
