"""Find the booking agencies behind DJs playing in NL, using RA artist bookingDetails.

Collects every artist on RA listings in the NL areas for the coming weeks, reads their
booking details, groups by agency domain, then reads each agency site for Instagram handles.
Output lines: AG<TAB>domain<TAB>artist count<TAB>instagram<TAB>sample artists
"""
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from .common import Http
from .find_instagram import SKIP

RA = "https://ra.co/graphql"
H = {"Content-Type": "application/json", "Referer": "https://ra.co/", "Origin": "https://ra.co"}
AREAS = [29, 13]  # Amsterdam, Netherlands (all) — 13 resolved below if needed
FREE = {"gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "icloud.com", "protonmail.com", "proton.me",
        "live.com", "live.nl", "hotmail.nl", "me.com", "gmx.de", "gmx.net", "web.de", "googlemail.com",
        "yahoo.co.uk", "hotmail.co.uk", "mail.com", "pm.me", "msn.com", "ziggo.nl", "kpnmail.nl", "planet.nl",
        "linktr.ee", "instagram.com", "facebook.com", "soundcloud.com", "ra.co", "bandcamp.com", "x.com",
        "twitter.com", "youtube.com", "mixcloud.com", "beatport.com", "spotify.com", "bit.ly", "lnk.to",
        "hoo.be", "beacons.ai", "outlook.de", "orange.fr", "free.fr", "libero.it", "t-online.de", "wp.pl",
        "seznam.cz", "yandex.ru", "mail.ru", "qq.com", "163.com", "naver.com"}


def resolve(http, slug, country="nl"):
    q = '{ area(areaUrlName: "%s", countryUrlCode: "%s") { id name } }' % (slug, country)
    return http.post_json(RA, {"query": q}, H)["data"]["area"]["id"]


def artist_ids(http, area, days=35):
    q = """query Q($f: FilterInputDtoInput, $p: Int){ eventListings(filters:$f, pageSize:100, page:$p){
      totalResults data { event { artists { id name } } } } }"""
    d = datetime.now()
    out = {}
    for p in range(1, 40):
        r = http.post_json(RA, {"query": q, "variables": {"p": p, "f": {"areas": {"eq": int(area)}, "listingDate": {
            "gte": d.strftime("%Y-%m-%dT00:00:00.000Z"),
            "lte": (d + timedelta(days=days)).strftime("%Y-%m-%dT23:59:59.999Z")}}}}, H)
        data = r["data"]["eventListings"]["data"]
        for row in data:
            for a in row["event"]["artists"]:
                out[a["id"]] = a["name"]
        if len(data) < 100:
            break
    return out


def booking_details(http, ids):
    res = {}
    ids = list(ids)
    for i in range(0, len(ids), 40):
        chunk = ids[i:i + 40]
        q = "{ " + " ".join(f'a{j}: artist(id: "{aid}") {{ id name bookingDetails area {{ name }} }}'
                            for j, aid in enumerate(chunk)) + " }"
        try:
            r = http.post_json(RA, {"query": q}, H)
        except Exception as e:  # noqa: BLE001
            print("ERR batch", e)
            continue
        for v in (r.get("data") or {}).values():
            if v:
                res[v["id"]] = v
    return res


def domains(text):
    text = text or ""
    found = set()
    for d in re.findall(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)", text):
        found.add(d.lower())
    for d in re.findall(r"(?:https?://)?(?:www\.)?([\w-]+(?:\.[\w-]+)*\.[a-z]{2,})(?:/[^\s<\"]*)?", text):
        if "@" not in d:
            found.add(d.lower())
    out = set()
    for d in found:
        parts = d.split(".")
        base = ".".join(parts[-3:]) if parts[-2] in ("co", "com") and len(parts) > 2 else ".".join(parts[-2:])
        if base not in FREE and not base.endswith((".png", ".jpg")):
            out.add(base)
    return out


def instagram_for(http, domain):
    found = Counter()
    for url in (f"https://{domain}", f"https://www.{domain}"):
        try:
            r = http.s.get(url, timeout=15)
            for h in re.findall(r"instagram\.com/([A-Za-z0-9_.]{2,30})", r.text):
                h = h.rstrip(".").lower()
                if h not in SKIP:
                    found[h] += 1
            if found or r.ok:
                break
        except Exception:  # noqa: BLE001
            continue
    return ",".join(h for h, _ in found.most_common(3)) or "-"


if __name__ == "__main__":
    http = Http(delay=0.6)
    areas = {resolve(http, s) for s in ("amsterdam", "rotterdam", "utrecht", "eindhoven", "thehague", "all")}
    ids = {}
    for a in areas:
        got = artist_ids(http, a)
        print("area", a, len(got))
        ids.update(got)
    print("artists", len(ids))
    det = booking_details(http, ids)
    by_dom = defaultdict(list)
    nl_dom = Counter()
    for v in det.values():
        for d in domains(v.get("bookingDetails")):
            by_dom[d].append(v["name"])
            if ((v.get("area") or {}).get("name") or "") in ("Amsterdam", "Rotterdam", "Utrecht", "Eindhoven",
                                                              "The Hague", "Netherlands", "All", "Nijmegen",
                                                              "Groningen"):
                nl_dom[d] += 1
    ranked = sorted(by_dom.items(), key=lambda kv: -len(kv[1]))
    for d, arts in ranked[:120]:
        if len(arts) < 2 and not d.endswith(".nl"):
            continue
        ig = instagram_for(http, d)
        print(f"AG\t{d}\t{len(arts)}\t{nl_dom[d]}\t{ig}\t{', '.join(sorted(set(arts))[:8])}")
