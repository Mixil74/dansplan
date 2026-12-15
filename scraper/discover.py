"""The discovery agent: finds new sources by itself, once a week.

1. Venue websites: every venue that Resident Advisor lists with its own website goes into the agenda
   reader (RA venues host electronic nights by definition; the reader drops the rest).
2. Instagram accounts: collectives and venues that (a) Resident Advisor lists as promoters, or
   (b) at least two of our sources tag in their posts. The language model judges each one on its bio
   and latest posts; artists, agencies, labels and off-topic accounts are left out.
Writes config.yaml, remembers what it judged in data/discover_state.json and appends a short report
to data/discover_report.md.
"""
import json
import os
import re
import time
from collections import Counter, defaultdict
from datetime import date
from urllib.parse import urlparse

import yaml

from .common import Http
from .config_edit import insert_agenda_site, insert_ig_account
from .suggestions import CONFIG, ROOT, ig_facts, judge

MAX_SITES = int(os.environ.get("DISCOVER_MAX_SITES", 25))
MAX_IG = int(os.environ.get("DISCOVER_MAX_IG", 15))
MIN_TAGGED_BY = 2
HISTORY_DAYS = int(os.environ.get("DISCOVER_HISTORY_DAYS", 182))
STATE = os.path.join(ROOT, "data", "discover_state.json")
REPORT = os.path.join(ROOT, "data", "discover_report.md")
SKIP_HOSTS = ("ra.co", "instagram.com", "facebook.com", "linktr.ee", "soundcloud.com", "eventbrite", "tiktok.com",
              "youtube.com", "x.com", "twitter.com", "google.com", "bit.ly", "dice.fm", "shotgun.live")
GOOD_KINDS = {"club", "collectief", "dj-cafe", "festival"}


def log(m):
    print(m, flush=True)


def load(path, default):
    try:
        with open(os.path.join(ROOT, path), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def host(url):
    return urlparse(url or "").netloc.lower().removeprefix("www.")


def known_hosts(cfg):
    hs = set()
    for s in cfg.get("jsonld_sources", []) + cfg.get("agenda_sites", []):
        for k in ("site", "url", "agenda", "venue_url"):
            if s.get(k):
                hs.add(host(s[k]))
        for u in s.get("listing_urls", []):
            hs.add(host(u))
    return hs


def norm(name):
    import re
    n = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    for w in ("amsterdam", "club", "the", "bar"):
        n = n.replace(w, "")
    return n


def venue_sites(cfg, events):
    """RA venues with their own website, busiest first. Skips venues we already read some other way."""
    seen = known_hosts(cfg)
    names = {norm(s.get("name")) for s in cfg.get("agenda_sites", []) + cfg.get("jsonld_sources", [])}
    names |= {norm(s.get("venue")) for s in cfg.get("jsonld_sources", []) if s.get("venue")}
    count, info = Counter(), {}
    for e in events:
        if not any(s["name"] == "Resident Advisor" for s in e.get("sources", [])):
            continue
        h = host(e.get("venue_url"))
        if not h or h in seen or any(x in h for x in SKIP_HOSTS) or norm(e.get("venue")) in names:
            continue
        count[h] += 1
        info.setdefault(h, {"name": e.get("venue") or h, "url": e["venue_url"], "city": e.get("city")})
    return [info[h] for h, _ in count.most_common()]


def ra_history(http, cfg):
    """Promoters of RA events in our areas over the past half year: the live part of RA's promoter
    directory (ra.co/promoters/nl/amsterdam), without the collectives that stopped years ago."""
    from datetime import datetime, timedelta
    from .sources import ra
    end = datetime.now()
    start = end - timedelta(days=HISTORY_DAYS)
    agg = {}
    for area in cfg["ra"]["areas"]:
        slug = area["slug"]
        area_id = area.get("id") or ra.resolve_area(http, slug, log)
        if not area_id:
            continue
        try:
            rows = ra._fetch_listings(http, area_id, slug, start, end, ra.LISTING_FIELDS_RICH, log)
        except Exception as e:  # noqa: BLE001
            log(f"RA history {slug} failed: {e}")
            continue
        log(f"RA history {slug}: {len(rows)} events in {HISTORY_DAYS} days")
        for row in rows:
            ev = row.get("event") or {}
            vname = (ev.get("venue") or {}).get("name") or ""
            for pr in ev.get("promoters") or []:
                ig = next((x.get("link") for x in pr.get("socialMediaLinks") or [] if x.get("platform") == "INSTAGRAM"), None)
                if not pr.get("name"):
                    continue
                a = agg.setdefault(pr["id"], {"name": pr["name"], "events": 0, "cities": [], "venues": set(), "instagram": None})
                a["events"] += 1
                a["venues"].add(vname)
                if area.get("city") and area.get("city") not in a["cities"]:
                    a["cities"].append(area.get("city"))
                if ig:
                    m = re.search(r"instagram\.com/([A-Za-z0-9_.]+)", ig)
                    a["instagram"] = m.group(1) if m else ig
    out = []
    for a in agg.values():
        k = norm(a["name"])
        a["is_venue"] = any(norm(v) and (norm(v) in k or k in norm(v)) for v in a.pop("venues"))
        out.append(a)
    return out


def ig_candidates(cfg, promoters, mentions):
    have = {a["handle"].lower() for a in (cfg.get("instagram") or {}).get("accounts", [])}
    cands = {}
    for p in promoters:
        h = (p.get("instagram") or "").lower().strip("@/ ")
        # Venues come in through their website; on Instagram we look for the collectives.
        if h and h not in have and p.get("events", 0) >= 2 and not p.get("is_venue"):
            cands[h] = {"why": f"RA promoter, {p.get('events')} events ({', '.join(c for c in p.get('cities') or [] if c)})",
                        "score": p.get("events", 0), "city": (p.get("cities") or [None])[0]}
    for h, m in mentions.items():
        n = len(m.get("by", []))
        if n >= MIN_TAGGED_BY and h not in have:
            c = cands.setdefault(h, {"why": "", "score": 0, "city": None})
            c["why"] = (c["why"] + "; " if c["why"] else "") + f"tagged by {n} of our sources ({', '.join(m['by'][:4])})"
            c["score"] += 5 * n
    return sorted(cands.items(), key=lambda kv: -kv[1]["score"])


def main():
    with open(CONFIG, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    events = load("site/events.json", {}).get("events", [])
    promoters = load("site/promoters.json", [])
    mentions = load("data/ig_mentions.json", {})
    state = load("data/discover_state.json", {})
    now = time.time()
    lines = [f"\n## {date.today().isoformat()}"]

    added_sites = 0
    for v in venue_sites(cfg, events)[:MAX_SITES]:
        insert_agenda_site(CONFIG, v)
        added_sites += 1
        lines.append(f"- agenda site: {v['name']} ({v['url']})")
    log(f"{added_sites} venue websites added to the agenda reader")

    http = Http(delay=1)
    hist = ra_history(http, cfg)
    by = {(p.get("instagram") or "").lower().strip("@/ "): p for p in promoters if p.get("instagram")}
    for p in hist:
        h = (p.get("instagram") or "").lower().strip("@/ ")
        if h and (h not in by or by[h].get("events", 0) < p["events"]):
            by[h] = p
    promoters = list(by.values())
    log(f"{len(hist)} RA promoters active in the last {HISTORY_DAYS} days, "
        f"{sum(1 for p in hist if p.get('instagram'))} with Instagram")
    judged = added_ig = 0
    for h, c in ig_candidates(cfg, promoters, mentions):
        if added_ig >= MAX_IG or judged >= MAX_IG * 3:
            break
        prev = state.get(h)
        if prev and now - prev.get("t", 0) < 60 * 86400:
            continue  # judged recently
        try:
            facts = ig_facts(http, h)
        except LookupError as e:
            log(f"Instagram not available: {e}")
            break
        except Exception as e:  # noqa: BLE001
            state[h] = {"t": now, "v": "not found", "why": str(e)[:120]}
            continue
        judged += 1
        v = judge(http, "@" + h, c["why"], facts)
        if not v:
            continue
        ok = v.get("relevant") and v.get("kind") in GOOD_KINDS
        state[h] = {"t": now, "v": "added" if ok else "rejected", "why": (v.get("reason") or "")[:160]}
        log(f"@{h}: {'ADD' if ok else 'skip'} ({v.get('kind')}): {v.get('reason')}  [{c['why']}]")
        if ok:
            insert_ig_account(CONFIG, {"handle": h, "name": v.get("name") or h, "venue": v.get("venue"),
                                       "city": v.get("city") or c.get("city"), "note": f"found {date.today().isoformat()}"})
            added_ig += 1
            lines.append(f"- instagram: @{h} ({v.get('name')}, {v.get('city')}): {c['why']}")
    log(f"{judged} Instagram accounts judged, {added_ig} added")
    if added_sites == 0 and added_ig == 0:
        lines.append("- nothing new")

    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=0, sort_keys=True)
    with open(REPORT, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
