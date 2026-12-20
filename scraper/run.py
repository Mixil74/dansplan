"""Run every source, geocode, merge duplicates, write site/events.json + site/status.json.

    python -m scraper.run                 # everything
    python -m scraper.run --only ra       # one source group (ra / jsonld)
    python -m scraper.run --no-geocode    # skip Nominatim lookups (fast test)
"""
import argparse
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime

import yaml

from .common import Http, event_id
from .dedupe import merge
from .geo import Geocoder
from .sources import agenda, instagram, jsonld, ra

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCES = {"ra": ra.scrape, "jsonld": jsonld.scrape, "agenda": agenda.scrape, "instagram": instagram.scrape}


def ig_handle(v):
    """RA stores Instagram as a handle or a full URL; return the bare handle."""
    if not v:
        return None
    v = str(v).strip().rstrip("/")
    v = v.split("instagram.com/")[-1].split("?")[0].lstrip("@").strip("/")
    return v or None


CITY_WORDS = {"amsterdam", "rotterdam", "utrecht", "eindhoven", "den", "haag", "groningen", "nijmegen", "maastricht",
              "club", "the", "events", "presents", "nl", "020", "010", "030", "ams", "adam"}


def promoter_key(name):
    """'Lofi Amsterdam' and 'Lofi' are one promoter; 'RADION ' and 'Radion' too."""
    from .common import norm
    words = [w for w in norm(name).split() if w not in CITY_WORDS]
    return " ".join(words) or norm(name)


def write_promoters(events, out_dir):
    """Promoters/collectives behind the coming events, most active first (site/promoters.json)."""
    agg = {}
    for e in events:
        for p in e.get("promoters", []):
            key = promoter_key(p["name"])
            a = agg.setdefault(key, {"name": p["name"].strip(), "ra": None, "instagram": None, "website": None,
                                     "followers": None, "area": p.get("area"), "sources": set(), "names": Counter(),
                                     "events": 0, "venues": Counter(), "cities": Counter(), "next": None})
            if p.get("url") and "ra.co" in p["url"]:
                a["ra"] = a["ra"] or p["url"]
            a["instagram"] = a["instagram"] or ig_handle(p.get("instagram"))
            a["website"] = a["website"] or p.get("website")
            a["followers"] = a["followers"] or p.get("followers")
            a["sources"].add(p.get("source") or "Resident Advisor")
            a["names"][p["name"].strip()] += 1
            a["events"] += 1
            if e.get("venue"):
                a["venues"][e["venue"]] += 1
            if e.get("city"):
                a["cities"][e["city"]] += 1
            if not a["next"] or e["date"] < a["next"]:
                a["next"] = e["date"]
    rows = []
    for a in agg.values():
        a["venues"] = [v for v, _ in a["venues"].most_common(3)]
        a["cities"] = [c for c, _ in a["cities"].most_common(2)]
        a["sources"] = sorted(a["sources"])
        a["name"] = max(a.pop("names").items(), key=lambda kv: (len(kv[0]), kv[1]))[0]  # the fullest spelling
        # A promoter whose name is (in) the venue it books is the venue itself.
        a["is_venue"] = any(promoter_key(v) and (promoter_key(v) in promoter_key(a["name"]) or promoter_key(a["name"]) in promoter_key(v))
                            for v in a["venues"])
        rows.append(a)
    rows.sort(key=lambda a: (-a["events"], -(a["followers"] or 0)))
    with open(os.path.join(out_dir, "promoters.json"), "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)


def sources_overview(cfg, raw, listed):
    """All configured sources, alphabetical, with today's counts (for site/scrapesources.html)."""
    out = [{"name": "Resident Advisor", "site": cfg["ra"].get("site", "https://ra.co"), "enabled": True,
            "note": f"{len(cfg['ra']['areas'])} areas"}]
    for s in cfg.get("jsonld_sources", []):
        out.append({"name": s["name"], "site": s.get("site") or s["listing_urls"][0],
                    "enabled": s.get("enabled", True) is not False, "note": s.get("note", "")})
    for a in cfg.get("agenda_sites", []):
        out.append({"name": a["name"], "site": a.get("url"), "enabled": a.get("enabled", True) is not False,
                    "note": "agenda read by language model"})
    for a in (cfg.get("instagram") or {}).get("accounts", []):
        out.append({"name": "@" + a["handle"], "site": f"https://www.instagram.com/{a['handle']}/",
                    "enabled": a.get("enabled", True) is not False, "note": a.get("name", ""), "instagram": True})
    for o in out:
        o["raw"] = raw.get(o["name"], 0)
        o["listed"] = listed.get(o["name"], 0)
    return sorted(out, key=lambda o: o["name"].lower())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(ROOT, "config.yaml"))
    ap.add_argument("--only", choices=list(SOURCES))
    ap.add_argument("--no-geocode", action="store_true")
    ap.add_argument("--out", default=os.path.join(ROOT, "site"))
    args = ap.parse_args()

    with open(args.config, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    lines = []

    def log(msg):
        line = f"{datetime.now():%H:%M:%S} {msg}"[:320]
        print(line, flush=True)
        lines.append(line)

    http = Http(delay=cfg.get("delay_seconds", 1.5))
    t0 = time.time()
    raw = []
    for name, fn in SOURCES.items():
        if args.only and name != args.only:
            continue
        try:
            got = fn(http, cfg, log)
            raw.extend(got)
        except Exception as e:  # noqa: BLE001
            log(f"{name}: bron crashte: {e}")

    per_source = Counter(e["sources"][0]["name"] for e in raw)
    log(f"Ruw: {len(raw)} events uit {dict(per_source)}")

    geo = Geocoder(os.path.join(ROOT, "data", "venues.json"), http,
                   cfg.get("nominatim_user_agent", "partymap-nl"),
                   max_lookups=0 if args.no_geocode else cfg.get("max_geocode_lookups", 150), log=log)
    manual_path = os.path.join(ROOT, "data", "venues_manual.json")
    if os.path.exists(manual_path):
        with open(manual_path, encoding="utf-8") as f:
            geo.cache.update({k: v for k, v in json.load(f).items() if not k.startswith("_")})
    for ev in raw:
        geo.locate(ev)
    geo.save()
    log(f"Geocoder: {geo.used} nieuwe opzoekingen")

    merged = merge(raw)
    no_loc = [e for e in merged if e.get("lat") is None]
    events = [e for e in merged if e.get("lat") is not None]
    for e in events:
        e["id"] = event_id(e)
        e["lat"], e["lon"] = round(e["lat"], 5), round(e["lon"], 5)
    events.sort(key=lambda e: (e["date"], e.get("start") or "", e["title"]))
    log(f"Na ontdubbelen: {len(merged)}; zonder locatie weggelaten: {len(no_loc)}")

    os.makedirs(args.out, exist_ok=True)
    now = datetime.now().isoformat(timespec="minutes")
    with open(os.path.join(args.out, "events.json"), "w", encoding="utf-8") as f:
        # Sources go along so the map page can show which ones cover the chosen area.
        src_list = [{"name": o["name"], "url": o["site"], "ig": bool(o.get("instagram"))}
                    for o in sources_overview(cfg, {}, {}) if o["enabled"]]
        json.dump({"generated": now, "sources": src_list, "events": events}, f, ensure_ascii=False, separators=(",", ":"))

    write_promoters(events, args.out)

    merged_per_source = Counter(s["name"] for e in events for s in e["sources"])
    status = {
        "generated": now,
        "seconds": round(time.time() - t0),
        "raw_per_source": dict(per_source),
        "listed_per_source": dict(merged_per_source),
        "total": len(events),
        "sources": sources_overview(cfg, per_source, merged_per_source),
        "without_location": [{"title": e["title"], "venue": e.get("venue"), "city": e.get("city"),
                              "url": e["sources"][0]["url"]} for e in no_loc[:100]],
        "log": lines[-400:],
    }
    with open(os.path.join(args.out, "status.json"), "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=1)
    from .sources import instagram as _ig
    line = f"gemini: {_ig.PAID_CALLS} prompts op de betaalde key; gratis key {_ig.FREE_OK} goed, {_ig.FREE_BAD} mislukt"
    log(line)
    status["log"] = status.get("log", []) + [line]
    try:
        from .report import build as build_report
        build_report(events, status, args.out)
    except Exception as e:  # noqa: BLE001  (the mail is nice to have, never worth a failed scrape)
        log(f"stats.json mislukt: {e}")

    # Fail the workflow only when everything came back empty (then keep yesterday's site).
    if not events:
        log("Geen enkel event gevonden; stoppen met foutcode zodat de oude site blijft staan.")
        sys.exit(1)


if __name__ == "__main__":
    main()
