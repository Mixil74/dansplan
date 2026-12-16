"""Merge the same party listed on several sites.

Two events are treated as one when they start on the same date and
  - are at the same place (venue names alike, or < 400 m apart), and
  - have similar titles or share at least two artists;
or when their titles are nearly identical within the same city.
"""
import math
from difflib import SequenceMatcher

from .common import norm

SOURCE_PRIORITY = ["Resident Advisor", "Partyflock"]  # whose fields win on conflict

STOP = {"presents", "pres", "x", "b2b", "and", "the", "de", "het", "een", "w", "with", "night", "nacht", "party", "feest"}


def _dist_km(a, b):
    if None in (a.get("lat"), a.get("lon"), b.get("lat"), b.get("lon")):
        return None
    r = 6371
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dp, dl = p2 - p1, math.radians(b["lon"] - a["lon"])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def _sim(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 0.9
    ta = {w for w in a.split() if w not in STOP}
    tb = {w for w in b.split() if w not in STOP}
    jacc = len(ta & tb) / max(1, len(ta | tb))
    return max(SequenceMatcher(None, a, b).ratio(), jacc)


def same_event(a, b):
    if a["date"] != b["date"]:
        return False
    same_place = False
    if a.get("venue") and b.get("venue") and _sim(a["venue"], b["venue"]) >= 0.75:
        same_place = True
    d = _dist_km(a, b)
    if d is not None and d < 0.4 and not (a.get("approx") or b.get("approx")):
        same_place = True
    shared_artists = len({norm(x) for x in a["artists"]} & {norm(x) for x in b["artists"]})
    title_sim = _sim(a["title"], b["title"])
    if same_place and (title_sim >= 0.5 or shared_artists >= 2):
        return True
    if same_place and (_artist_post(a, b) or _artist_post(b, a)):
        return True
    same_city = norm(a.get("city")) and norm(a.get("city")) == norm(b.get("city"))
    return bool(same_city and title_sim >= 0.88)


def _artist_post(big, small):
    """`small` is one artist announced for the party `big` ("Caim at Colorfloor", "Bambi"):
    collectives often post each act of a lineup separately."""
    import re
    clean = lambda x: norm(re.sub(r"\([^)]*\)", "", x))   # "Bambi (FR)" is Bambi  # noqa: E731
    lineup = {clean(x) for x in big["artists"] if len(clean(x)) >= 3}
    if len(lineup) < 2:
        return False
    mine = {clean(x) for x in small["artists"] if clean(x)}
    if mine and mine <= lineup:
        return True
    t = clean(small["title"])
    return any(t == x or t.startswith(x + " ") for x in lineup)


def _rank(ev):
    names = [s["name"] for s in ev["sources"]]
    for i, p in enumerate(SOURCE_PRIORITY):
        if p in names:
            return i
    return len(SOURCE_PRIORITY)


def merge(events):
    events = sorted(events, key=_rank)
    by_date = {}
    out = []
    for ev in events:
        bucket = by_date.setdefault(ev["date"], [])
        target = next((x for x in bucket if same_event(x, ev)), None)
        if not target:
            bucket.append(ev)
            out.append(ev)
            continue
        have = {s["url"] for s in target["sources"]}
        target["sources"] += [s for s in ev["sources"] if s["url"] not in have]
        known = {norm(a) for a in target["artists"]}
        target["artists"] += [a for a in ev["artists"] if norm(a) not in known]
        for k in ("venue", "address", "city", "image", "start", "end", "attending", "venue_url"):
            if not target.get(k) and ev.get(k):
                target[k] = ev[k]
        if target.get("approx") and not ev.get("approx") and ev.get("lat") is not None:
            target["lat"], target["lon"] = ev["lat"], ev["lon"]
            target.pop("approx", None)
        target["genres"] = sorted(set(target["genres"]) | set(ev["genres"]))
        have_p = {p["name"] for p in target.get("promoters", [])}
        target["promoters"] = target.get("promoters", []) + [p for p in ev.get("promoters", []) if p["name"] not in have_p]
        if ev["kind"] == "festival":
            target["kind"] = "festival"
        if ev["end_date"] > target["end_date"]:
            target["end_date"] = ev["end_date"]
    return out
