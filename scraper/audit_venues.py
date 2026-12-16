"""Check where venues sit on the map.

Venues without coordinates from their source were placed by asking OpenStreetMap for the venue
*name*, which goes wrong for names like OCCII or Stupid (a namesake elsewhere, or the town centre).
This agent asks Gemini with Google Search for the real street address, geocodes that address, and
writes a correction to data/venues_manual.json when the map is more than ~150 m off.
Checked venues are remembered in data/venue_audit.json for 90 days.

    python -m scraper.audit_venues            # all venues on the map that need it
    AUDIT_MAX=40 python -m scraper.audit_venues
"""
import json
import os
import re
import time

from .common import Http, norm
from .geo import km, in_bbox
from .sources import instagram as ig

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "data", "venues.json")
MANUAL = os.path.join(ROOT, "data", "venues_manual.json")
AUDIT = os.path.join(ROOT, "data", "venue_audit.json")
REPORT = os.path.join(ROOT, "data", "venue_audit_report.md")
MAX = int(os.environ.get("AUDIT_MAX", 400))
ONLY = [norm(x) for x in os.environ.get("AUDIT_ONLY", "").split(",") if x.strip()]   # check these names, whatever their source
OFF_KM = 0.15

PROMPT = """Find the current street address of this nightlife venue in the Netherlands or Belgium.
Venue: {venue}
Town: {city}
Search the web. Prefer the venue's own website, Google Maps or Resident Advisor.
Answer with JSON only: {{"street": "street name and number", "postcode": "1234 AB or empty", "city": "town",
"confident": true or false, "note": "one short line, e.g. closed, moved, no fixed venue"}}
If the venue has no fixed address (a collective, a secret location, TBA) set street to "" and confident to false."""


def log(msg):
    print(msg, flush=True)


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def ask_address(http, venue, city):
    key = os.environ.get("GEMINI_SEARCH_KEY") or os.environ.get("GEMINI_API_KEY")
    models = [m for m in ig._gemini_candidates(http, key, log) if "lite" not in m][:2] or ["gemini-2.5-flash"]
    body = {"contents": [{"role": "user", "parts": [{"text": PROMPT.format(venue=venue, city=city)}]}],
            "tools": [{"google_search": {}}], "generationConfig": {"temperature": 0}}
    for model in models:
        for attempt in range(2):
            try:
                r = http.s.post(f"{ig.GEMINI_BASE}/models/{model}:generateContent", timeout=90, json=body,
                                headers={"x-goog-api-key": key, "Content-Type": "application/json"})
            except Exception as e:  # noqa: BLE001
                log(f"  {model}: {type(e).__name__}")
                break
            if r.status_code == 429 and attempt == 0:
                time.sleep(20)
                continue
            if r.status_code != 200:
                log(f"  {model} gaf {r.status_code}")
                break
            try:
                txt = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
                m = re.search(r"\{.*\}", txt, re.S)
                out = json.loads(m.group(0)) if m else None
                return out if isinstance(out, dict) else None
            except Exception:  # noqa: BLE001
                return None
    return None


def geocode_address(http, street, postcode, city):
    """Nominatim on the street address (structured), postcode first because it is the most precise."""
    tries = []
    if street and city:
        tries.append({"street": street, "city": city, "postalcode": postcode or None})
        tries.append({"street": street, "city": city})
    if postcode:
        tries.append({"postalcode": postcode, "country": "nl"})
    for q in tries:
        q = {k: v for k, v in q.items() if v}
        time.sleep(1.1)
        try:
            r = http.s.get("https://nominatim.openstreetmap.org/search", timeout=20,
                           params={**q, "format": "jsonv2", "limit": 1, "countrycodes": "nl,be"},
                           headers={"User-Agent": "dansplan-venue-audit (github.com/Mixil74/dansplan)"})
            res = r.json()
        except Exception:  # noqa: BLE001
            continue
        if res:
            lat, lon = float(res[0]["lat"]), float(res[0]["lon"])
            if in_bbox(lat, lon):
                return lat, lon
    return None


def main():
    http = Http(delay=0.5)
    events = _load(os.path.join(ROOT, "site", "events.json"), {}).get("events", [])
    cache = _load(CACHE, {})
    manual = _load(MANUAL, {})
    audit = _load(AUDIT, {})
    now = time.time()

    # Venues on the map whose position did not come from the source itself.
    todo = {}
    for e in events:
        key = f"{norm(e.get('venue'))}|{norm(e.get('city'))}"
        how = (manual.get(key) or cache.get(key) or {}).get("how")
        if not e.get("venue"):
            continue
        if ONLY:
            if not any(o in norm(e["venue"]) for o in ONLY):
                continue
        elif how in ("source", "audit", "manual") or now - audit.get(key, {}).get("t", 0) < 90 * 86400:
            continue
        todo.setdefault(key, {"venue": e["venue"], "city": e.get("city") or "", "lat": e["lat"], "lon": e["lon"],
                              "n": 0, "how": how})
        todo[key]["n"] += 1
    keys = sorted(todo, key=lambda k: -todo[k]["n"])[:MAX]
    log(f"{len(todo)} zalen zonder bronlocatie op de kaart; nu {len(keys)} controleren")

    fixed, ok, unknown = [], [], []
    for i, key in enumerate(keys):
        v = todo[key]
        found = ask_address(http, v["venue"], v["city"])
        rec = {"t": now, "venue": v["venue"], "city": v["city"]}
        if not found or not found.get("street") or not found.get("confident"):
            rec["result"] = "unknown"
            rec["note"] = (found or {}).get("note", "")
            unknown.append((v, rec["note"]))
            audit[key] = rec
            log(f"[{i+1}] {v['venue']} ({v['city']}): geen vast adres gevonden {rec['note']}")
            continue
        city = found.get("city") or v["city"]
        pos = geocode_address(http, found["street"], found.get("postcode"), city)
        rec.update(address=f"{found['street']}, {found.get('postcode', '')} {city}".replace("  ", " "), note=found.get("note", ""))
        if not pos:
            rec["result"] = "address not on OSM"
            unknown.append((v, f"adres {rec['address']} niet gevonden op de kaart"))
            audit[key] = rec
            log(f"[{i+1}] {v['venue']}: adres {rec['address']} niet te geocoderen")
            continue
        off = km(v["lat"], v["lon"], *pos)
        rec["off_km"] = round(off, 2)
        if off > OFF_KM:
            manual[key] = {"lat": round(pos[0], 6), "lon": round(pos[1], 6), "city": city, "how": "audit",
                           "address": rec["address"]}
            rec["result"] = "fixed"
            fixed.append((v, rec["address"], off))
            log(f"[{i+1}] {v['venue']}: stond {off:.2f} km verkeerd -> {rec['address']}")
        else:
            rec["result"] = "ok"
            ok.append(v)
            log(f"[{i+1}] {v['venue']}: klopt ({off*1000:.0f} m)")
        audit[key] = rec
        if (i + 1) % 20 == 0:   # save as we go: a timeout loses nothing
            _save(manual, audit)
    _save(manual, audit)

    lines = [f"## {time.strftime('%Y-%m-%d')}: {len(keys)} zalen gecontroleerd",
             f"{len(fixed)} verplaatst, {len(ok)} klopten al, {len(unknown)} zonder vast adres", ""]
    lines += [f"- verplaatst: {v['venue']} ({v['city']}) {d:.1f} km naar {a}" for v, a, d in fixed]
    lines += [f"- onbekend: {v['venue']} ({v['city']}) {n}" for v, n in unknown]
    old = ""
    if os.path.exists(REPORT):
        with open(REPORT, encoding="utf-8") as f:
            old = f.read()
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n\n" + old)
    log("\n".join(lines))


def _save(manual, audit):
    with open(MANUAL, "w", encoding="utf-8") as f:
        json.dump(manual, f, ensure_ascii=False, indent=1)
    with open(AUDIT, "w", encoding="utf-8") as f:
        json.dump(audit, f, ensure_ascii=False, indent=1, sort_keys=True)


if __name__ == "__main__":
    main()
