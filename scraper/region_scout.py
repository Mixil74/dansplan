"""Find dance-music venues, club nights and collectives in a region we don't cover yet.

RA already covers all of the Netherlands, so this is about the rest: the local clubs, cafés with DJs,
festivals and collectives whose parties are only on their own site or on Instagram. Gemini with
Google Search lists candidates per town; each one then goes through the same checks as a mailbox
suggestion (find the site or handle, judge relevance, add the agenda or the Instagram account).

    python -m scraper.region_scout                       # the regions in config.yaml (scout_regions)
    SCOUT_ONLY=Zaanstreek python -m scraper.region_scout
Results: data/scout_report.md
"""
import json
import os
import re
import time

import yaml

from .common import Http
from .sources import instagram as ig
from . import suggestions as sg

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "config.yaml")
REPORT = os.path.join(ROOT, "data", "scout_report.md")
STATE = os.path.join(ROOT, "data", "scout_state.json")

PROMPT = """List places and organisers for electronic dance music nights (house, techno, disco, drum & bass,
dance parties, club nights, DJ cafés, dance festivals) in {towns} (the Netherlands).
Search the web: Instagram, Resident Advisor, Partyflock, local news, venue sites.
Include: clubs, music venues that host club nights, bars/cafés with regular DJ nights, party collectives
and organisers based there, recurring dance festivals there. Leave out: cover bands, schlager/après-ski-only
venues, karaoke, places that closed.
Answer with a JSON list only, at most 25 items:
[{{"name": "...", "town": "...", "type": "club|venue|dj-bar|collective|festival",
   "website": "https://... or empty", "instagram": "handle without @ or empty"}}]"""


def log(msg):
    print(msg, flush=True)


def ask(http, towns):
    key = os.environ.get("GEMINI_SEARCH_KEY") or os.environ.get("GEMINI_API_KEY")
    models = [m for m in ig._gemini_candidates(http, key, log) if "lite" not in m][:2] or ["gemini-2.5-flash"]
    body = {"contents": [{"role": "user", "parts": [{"text": PROMPT.format(towns=", ".join(towns))}]}],
            "tools": [{"google_search": {}}], "generationConfig": {"temperature": 0.2}}
    for model in models:
        try:
            r = http.s.post(f"{ig.GEMINI_BASE}/models/{model}:generateContent", timeout=180, json=body,
                            headers={"x-goog-api-key": key, "Content-Type": "application/json"})
        except Exception as e:  # noqa: BLE001
            log(f"  {model}: {type(e).__name__}")
            continue
        if r.status_code != 200:
            log(f"  {model} gaf {r.status_code}: {r.text[:200]}")
            continue
        txt = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
        m = re.search(r"\[.*\]", txt, re.S)
        try:
            out = json.loads(m.group(0)) if m else []
        except ValueError:
            out = []
        return [x for x in out if isinstance(x, dict) and x.get("name")]
    return []


class LocalBox:
    """Stands in for the mailbox: collects the verdicts instead of writing them back."""
    def __init__(self):
        self.results = []

    def mark(self, row, status, note):
        log(f"  -> {status}: {note}")
        self.results.append((row, status, note))


def main():
    with open(CONFIG, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    regions = cfg.get("scout_regions", [])
    only = os.environ.get("SCOUT_ONLY", "").strip().lower()
    if only:
        regions = [r for r in regions if r["name"].lower() == only]
    try:
        with open(STATE, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    http = Http(delay=1)
    lines = [f"## {time.strftime('%Y-%m-%d')}"]
    for reg in regions:
        cands = ask(http, reg["towns"])
        log(f"{reg['name']}: {len(cands)} kandidaten")
        box = LocalBox()
        for c in cands:
            name = c["name"].strip()
            sid = f"{reg['name']}|{name.lower()}"
            if sid in state:
                continue
            inp = c.get("website") or (("@" + c["instagram"].lstrip("@")) if c.get("instagram") else name)
            note = f"{c.get('type', '')} in {c.get('town', '')}; suggested by the region scout"
            log(f"{name} ({c.get('town')}): {inp}")
            item = {"row": name, "input": inp, "note": note}
            try:
                sg.handle_one(http, box, item)
            except Exception as e:  # noqa: BLE001
                box.mark(name, "error", str(e))
            # A dead website: give the Instagram handle a chance too.
            if box.results and box.results[-1][1] == "rejected" and c.get("website") and c.get("instagram"):
                sg.handle_one(http, box, {"row": name, "input": "@" + c["instagram"].lstrip("@"), "note": note})
            status = box.results[-1][1] if box.results else "?"
            if status != "wacht":
                state[sid] = status
        added = [r for r in box.results if r[1] == "added"]
        lines.append(f"- {reg['name']}: {len(cands)} gevonden, {len(added)} toegevoegd")
        lines += [f"  - {r[0]}: {r[2]}" for r in added]
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1, sort_keys=True)
    old = open(REPORT, encoding="utf-8").read() if os.path.exists(REPORT) else ""
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n\n" + old)
    log("\n".join(lines))


if __name__ == "__main__":
    main()
