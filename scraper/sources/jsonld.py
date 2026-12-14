"""Generic scraper for sites that publish schema.org Event data as JSON-LD.

Most Dutch ticket/agenda sites and club websites embed this for Google's
event search, so one parser covers many sources. Per source the config
gives listing pages and, optionally, a regex for detail-page links to
follow when the listing itself carries no JSON-LD.
"""
import json
import os
import re
import time
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from ..common import make_event, parse_dt

EVENT_TYPES = {"event", "musicevent", "festival", "danceevent", "socialevent", "theaterevent", "eventseries"}


def _walk(obj):
    """Yield every dict inside a JSON-LD blob (handles @graph, lists, nesting)."""
    if isinstance(obj, list):
        for x in obj:
            yield from _walk(x)
    elif isinstance(obj, dict):
        yield obj
        for k in ("@graph", "itemListElement", "item", "subEvent", "event", "events"):
            if k in obj:
                yield from _walk(obj[k])


def _types(o):
    t = o.get("@type") or []
    if isinstance(t, str):
        t = [t]
    return {x.lower() for x in t if isinstance(x, str)}


def extract_events(html):
    soup = BeautifulSoup(html, "html.parser")
    found = []
    for tag in soup.find_all("script", type=lambda v: v and "ld+json" in v):
        raw = tag.string or tag.get_text() or ""
        raw = raw.strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            # Some sites put several objects or trailing commas in one tag.
            try:
                data = json.loads(re.sub(r",\s*([}\]])", r"\1", raw))
            except json.JSONDecodeError:
                continue
        for o in _walk(data):
            if _types(o) & EVENT_TYPES and o.get("startDate"):
                found.append(o)
    return found, soup


def _text(v):
    if isinstance(v, list):
        v = v[0] if v else None
    if isinstance(v, dict):
        return v.get("name") or v.get("@id")
    return v


def _location(loc):
    if isinstance(loc, list):
        loc = next((l for l in loc if isinstance(l, dict) and _types(l) & {"place", "musicvenue", "nightclub", "eventvenue"}), loc[0] if loc else {})
    if not isinstance(loc, dict):
        return {"venue": loc if isinstance(loc, str) else None}
    addr = loc.get("address") or {}
    city = street = country = None
    if isinstance(addr, dict):
        city = addr.get("addressLocality")
        street = addr.get("streetAddress")
        country = _text(addr.get("addressCountry"))
    elif isinstance(addr, str):
        street = addr
    geo = loc.get("geo") or {}
    def f(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return None
    return {
        "url": _text(loc.get("url")) or _text(loc.get("sameAs")),
        "venue": loc.get("name"),
        "address": street,
        "city": city,
        "country": country,
        "lat": f(geo.get("latitude")) if isinstance(geo, dict) else None,
        "lon": f(geo.get("longitude")) if isinstance(geo, dict) else None,
    }


def _performers(o):
    p = o.get("performer") or o.get("performers") or []
    if isinstance(p, dict):
        p = [p]
    if isinstance(p, str):
        p = [p]
    return [(_text(x) or "").strip() for x in p if _text(x)]


DANCE = re.compile(
    r"techno|house|\bdj\b|\bdjs\b|dj's|rave|club|party|dance|dancing|drum ?(&|and|n) ?bass|\bdnb\b|jungle|garage"
    r"|disco|hardstyle|hardcore|trance|electro|elektro|b2b|all ?night|\bedm\b|dubstep|afro|amapiano|ballroom|\bukg\b"
    r"|breakbeat|\bbreaks\b|\bbass\b|psytrance|minimal|acid|italo|baile|reggaeton|dancehall"
    r"|awakenings|dekmantel|verknipt|dgtl|time ?warp|loveland|mysteryland|defqon|thunderdome|q-dance|qlimax"
    r"|soenda|straf_?werk|by the creek|into the woods|lente ?kabinet|wildeburg|draaimolen|elrow|toffler",
    re.I)


STRICT = re.compile(
    r"techno|\bhouse\b|rave|\bdj\b|\bdjs\b|dj's|drum ?(&|and|n) ?bass|\bdnb\b|jungle|hardstyle|hardcore|trance"
    r"|\bb2b\b|all ?night|disco|\bukg\b|garage|club ?night|clubnacht|electronic|elektronisch|amapiano|afrobeats?"
    r"|awakenings|dekmantel|verknipt|dgtl|time ?warp|q-dance|soenda|into the woods|\bedm\b",
    re.I)


def is_dance(o, strict=False):
    """Rough check for dance events. strict: only name/genre count (pop venues, whose
    descriptions use words like 'dansen' and 'club' for any concert)."""
    if strict:
        parts = [o.get("name"), o.get("genre"), o.get("keywords")]
        text = " ".join(json.dumps(x, ensure_ascii=False) if not isinstance(x, str) else x for x in parts if x)
        return bool(STRICT.search(text))
    parts = [o.get("name"), o.get("description"), o.get("genre"), o.get("keywords"), o.get("additionalType")]
    text = " ".join(json.dumps(x, ensure_ascii=False) if not isinstance(x, str) else x for x in parts if x)
    return bool(DANCE.search(text))


def _organizers(o, src):
    """schema.org organizer(s) as promoters; Instagram from sameAs/url when present."""
    org = o.get("organizer") or []
    if isinstance(org, dict) or isinstance(org, str):
        org = [org]
    out = []
    for g in org:
        if isinstance(g, str):
            g = {"name": g}
        if not isinstance(g, dict) or not g.get("name"):
            continue
        links = g.get("sameAs") or []
        if isinstance(links, str):
            links = [links]
        links = links + [g.get("url")] if isinstance(g.get("url"), str) else links
        ig = next((l for l in links if isinstance(l, str) and "instagram.com/" in l), None)
        site = next((l for l in links if isinstance(l, str) and "instagram.com/" not in l), None)
        name = str(g["name"]).strip()
        if name.lower() in {(src.get("name") or "").lower(), (src.get("venue") or "").lower()}:
            continue  # the source itself isn't news
        out.append({"id": None, "name": name, "url": site, "instagram": ig, "website": site,
                    "followers": None, "area": None, "source": src["name"]})
    return out


def to_event(o, src, page_url):
    if src.get("dance_only") and not is_dance(o, strict=src.get("dance_only") == "strict"):
        return None
    st = parse_dt(o.get("startDate"))
    if not st:
        return None
    loc = _location(o.get("location"))
    country = (loc.get("country") or "").lower()
    if country and not any(c in country for c in ("nl", "nederland", "netherlands", "be", "belg")):
        return None
    has_time = "T" in str(o.get("startDate"))
    image = o.get("image")
    if isinstance(image, list):
        image = image[0] if image else None
    if isinstance(image, dict):
        image = image.get("url")
    url = _text(o.get("url")) or page_url
    # A venue link only counts when it points away from the source site itself.
    venue_url = loc.get("url") if isinstance(loc.get("url"), str) else None
    if venue_url and urlparse(urljoin(page_url, venue_url)).netloc == urlparse(page_url).netloc:
        venue_url = None
    return make_event(
        promoters=_organizers(o, src),
        venue_url=venue_url or src.get("venue_url"),
        title=o.get("name"),
        start=st,
        end=parse_dt(o.get("endDate")),
        has_time=has_time,
        venue=loc.get("venue") or src.get("venue"),
        address=loc.get("address"),
        city=loc.get("city") or src.get("city"),
        lat=loc.get("lat") if loc.get("lat") is not None else src.get("lat"),
        lon=loc.get("lon") if loc.get("lon") is not None else src.get("lon"),
        kind=src.get("kind", "club"),
        artists=_performers(o),
        image=image if isinstance(image, str) else None,
        source=src["name"],
        url=urljoin(page_url, url) if isinstance(url, str) else page_url,
    )


def _expand(urls, days_ahead):
    """Replace {ym} with every year-month from now until the horizon."""
    months, d = [], datetime.now().replace(day=1)
    end = datetime.now() + timedelta(days=days_ahead)
    while d <= end:
        months.append(d.strftime("%Y-%m"))
        d = (d + timedelta(days=32)).replace(day=1)
    out = []
    for u in urls:
        if "{ym}" in u:
            out.extend(u.replace("{ym}", m) for m in months)
        else:
            out.append(u)
    return out


CACHE_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "detail_cache.json")


def _load_cache():
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(cache):
    # Drop entries older than 30 days so the file doesn't grow forever.
    cutoff = time.time() - 30 * 86400
    cache = {k: v for k, v in cache.items() if v.get("t", 0) > cutoff}
    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, separators=(",", ":"))


def _links(soup, base, rx):
    out = []
    for a in soup.find_all("a", href=True):
        full = urljoin(base, a["href"]).split("#")[0]
        if rx.search(full) and full not in out:
            out.append(full)
    return out


def scrape_source(http, src, cfg, log, cache=None):
    cache = {} if cache is None else cache
    horizon = datetime.now() + timedelta(days=src.get("days_ahead", cfg.get("days_ahead", 60)))
    yesterday = datetime.now() - timedelta(days=1)
    follow = re.compile(src["follow"]) if src.get("follow") else None
    max_details = src.get("max_details", 120)
    events, detail_urls = [], []
    listing = _expand(src["listing_urls"], cfg.get("days_ahead", 60))
    expand = re.compile(src["listing_expand"]) if src.get("listing_expand") else None
    i = 0
    while i < len(listing):
        url = listing[i]
        i += 1
        try:
            html = http.get(url).text
        except Exception as e:  # noqa: BLE001
            log(f"{src['name']}: {url} mislukt: {e}")
            continue
        objs, soup = extract_events(html)
        if expand:
            for extra in _links(soup, url, expand):
                if extra not in listing:
                    listing.append(extra)
        for o in objs:
            ev = to_event(o, src, url)
            if ev:
                events.append(ev)
        if follow:
            for full in _links(soup, url, follow):
                if full not in detail_urls:
                    detail_urls.append(full)
        log(f"{src['name']}: {url}: {len(objs)} JSON-LD events, {len(detail_urls)} detaillinks tot nu toe")

    # Only visit detail pages when listings gave too little.
    if follow and detail_urls and (src.get("always_follow") or len(events) < 5):
        ttl = src.get("detail_ttl_days", 3) * 86400
        fetched = cached = 0
        for durl in detail_urls:
            hit = cache.get(durl)
            if hit and hit.get("v") == 2 and time.time() - hit["t"] < ttl:
                objs = hit["o"]
                cached += 1
            elif fetched < max_details:
                try:
                    objs, _ = extract_events(http.get(durl).text)
                except Exception as e:  # noqa: BLE001
                    log(f"{src['name']}: detail {durl} mislukt: {e}")
                    continue
                objs = objs[:1]  # first Event on a detail page is the page's own event
                for o in objs:
                    if isinstance(o.get("description"), str):
                        o["description"] = o["description"][:600]  # enough for the dance filter
                cache[durl] = {"t": time.time(), "o": objs, "v": 2}
                fetched += 1
            else:
                continue
            for o in objs:
                ev = to_event(o, src, durl)
                if ev:
                    events.append(ev)
        log(f"{src['name']}: {len(detail_urls)} detaillinks, {fetched} opgehaald, {cached} uit cache")

    kept = [e for e in events if yesterday.date().isoformat() <= e["end_date"] and e["date"] <= horizon.date().isoformat()]
    log(f"{src['name']}: {len(kept)} events binnen de periode")
    return kept


def scrape(http, cfg, log):
    out = []
    cache = _load_cache()
    for src in cfg.get("jsonld_sources", []):
        if src.get("enabled", True) is False:
            continue
        try:
            out.extend(scrape_source(http, src, cfg, log, cache))
        except Exception as e:  # noqa: BLE001
            log(f"{src['name']}: onverwachte fout: {e}")
    _save_cache(cache)
    return out
