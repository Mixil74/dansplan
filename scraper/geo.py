"""Coordinates for venues: source data first, then a cache, then OpenStreetMap
Nominatim (max 1 request/second per their usage policy), then the city centre."""
import json
import os
import time

from .cities import lookup_city
from .common import norm

NOMINATIM = "https://nominatim.openstreetmap.org/search"
MISS = {"miss": True}
# Rough bounding box for NL + Flemish border region, to reject wrong matches.
BBOX = (49.45, 2.5, 53.7, 8.2)   # NL, all of Belgium, and Germany up to the Ruhr, Münster and Osnabrück


def km(a_lat, a_lon, b_lat, b_lon):
    import math
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b_lon - a_lon) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


MAX_KM_FROM_TOWN = 25


def in_bbox(lat, lon):
    return lat is not None and lon is not None and BBOX[0] <= lat <= BBOX[2] and BBOX[1] <= lon <= BBOX[3]


class Geocoder:
    def __init__(self, cache_path, http, user_agent, max_lookups=150, log=print):
        self.path = cache_path
        self.http = http
        self.ua = user_agent
        self.max = max_lookups
        self.used = 0
        self.log = log
        self.cache = {}
        self.started = time.time()
        self.max_seconds = 15 * 60  # the rest is looked up next run
        if os.path.exists(cache_path):
            with open(cache_path, encoding="utf-8") as f:
                self.cache = json.load(f)

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.cache, f, ensure_ascii=False, indent=1, sort_keys=True)

    def _nominatim(self, q):
        """Returns a hit dict, MISS when OSM really has nothing, or None on error/budget."""
        if self.used >= self.max or time.time() - self.started > self.max_seconds:
            return None
        self.used += 1
        time.sleep(1.1)
        try:
            r = self.http.s.get(NOMINATIM, params={"q": q, "format": "jsonv2", "limit": 1,
                                                   "countrycodes": "nl,be,de"},
                                headers={"User-Agent": self.ua}, timeout=20)
            r.raise_for_status()
            res = r.json()
            if res:
                lat, lon = float(res[0]["lat"]), float(res[0]["lon"])
                if in_bbox(lat, lon):
                    return {"lat": lat, "lon": lon, "city": None, "how": "nominatim", "q": q}
            return MISS
        except Exception as e:  # noqa: BLE001
            self.log(f"geocoder: {q!r} mislukt: {e}")
        return None

    def _town(self, city):
        """Centre of a town/village: built-in table, else cached Nominatim lookup."""
        if not city:
            return None
        hit = lookup_city(city)
        if hit:
            return {"lat": hit[1], "lon": hit[2]}
        key = f"|{norm(city)}"
        cached = self.cache.get(key)
        if cached and not cached.get("miss"):
            return cached
        if cached and cached.get("miss") and time.time() - cached.get("t", 0) < 14 * 86400:
            return None
        res = self._nominatim(f"{city}, Nederland")
        if res is MISS:
            res = self._nominatim(city)
        if res is None:
            return None  # error or budget: try again next run
        self.cache[key] = {**res, "how": "town"} if res is not MISS else {"miss": True, "t": time.time()}
        return None if res is MISS else res

    def locate(self, ev):
        """Fill ev lat/lon (+ city if missing). Sets ev['approx']=True for city-centre fallback."""
        city_hit = lookup_city(ev.get("city"))
        if city_hit:
            ev["city"] = city_hit[0]
        if in_bbox(ev.get("lat"), ev.get("lon")):
            placeholder = float(ev["lat"]).is_integer() and float(ev["lon"]).is_integer()
            town = None if placeholder else self._town(ev.get("city"))
            far = town and km(ev["lat"], ev["lon"], town["lat"], town["lon"]) > MAX_KM_FROM_TOWN
            if not placeholder and not far:
                self._remember(ev, "source")
                return
            ev["lat"] = ev["lon"] = None  # bogus source coordinates: look it up ourselves
        key = f"{norm(ev.get('venue'))}|{norm(ev.get('city'))}"
        hit = self.cache.get(key)
        stale_miss = hit and hit.get("miss") and time.time() - hit.get("t", 0) > 14 * 86400
        if (hit is None or stale_miss) and ev.get("venue"):
            queries = [", ".join(p for p in (ev["venue"], ev.get("address"), ev.get("city")) if p)]
            if ev.get("address") and ev.get("city"):
                queries.append(f"{ev['address']}, {ev['city']}")
            if ev.get("city"):
                queries.append(f"{ev['venue']}, {ev['city']}")
            errored = False
            hit = None
            for q in dict.fromkeys(queries):
                res = self._nominatim(q)
                if res is None:
                    errored = True
                    break
                if res is not MISS:
                    hit = res
                    break
            if hit:
                self.cache[key] = hit
            elif not errored:
                # A real miss: remember it for two weeks; errors are retried next run.
                self.cache[key] = {"miss": True, "t": time.time()}
        town = self._town(ev.get("city"))
        if hit and not hit.get("miss"):
            # Sanity check: "Ruis, Alkmaar" must not land in the Wadden Sea.
            if town and km(hit["lat"], hit["lon"], town["lat"], town["lon"]) > MAX_KM_FROM_TOWN:
                self.log(f"geocoder: {ev.get('venue')} ({ev.get('city')}) lag te ver van de plaats; plaatsnaam gebruikt")
                hit = None
        if hit and not hit.get("miss"):
            ev["lat"], ev["lon"] = hit["lat"], hit["lon"]
            if not ev.get("city") and hit.get("city"):
                ev["city"] = hit["city"]
            return
        if town:
            ev["lat"], ev["lon"] = town["lat"], town["lon"]
            ev["approx"] = True

    def _remember(self, ev, how):
        if not ev.get("venue"):
            return
        key = f"{norm(ev.get('venue'))}|{norm(ev.get('city'))}"
        if key not in self.cache or self.cache[key].get("miss"):
            self.cache[key] = {"lat": ev["lat"], "lon": ev["lon"], "city": ev.get("city"), "how": how}
