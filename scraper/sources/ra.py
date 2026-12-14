"""Resident Advisor via the GraphQL endpoint the ra.co website itself uses.

Not a documented public API: field names can change without notice. The
scraper therefore tries a rich query first (venue address + coordinates) and
falls back to a minimal query that is known to have worked for years.
"""
import re
from datetime import datetime, timedelta

from ..common import make_event, parse_dt

URL = "https://ra.co/graphql"

LISTING_FIELDS_RICH = """
  id date startTime endTime title contentUrl flyerFront attending
  artists { id name }
  genres { name }
  venue { id name contentUrl website address area { name } location { latitude longitude } }
  promoters { id name contentUrl website followerCount area { name } socialMediaLinks { link platform } }
"""
LISTING_FIELDS_MIN = """
  id date startTime endTime title contentUrl flyerFront attending
  artists { id name }
  venue { id name contentUrl }
"""

LISTINGS_QUERY = """
query GET_EVENT_LISTINGS($filters: FilterInputDtoInput, $pageSize: Int, $page: Int) {
  eventListings(filters: $filters, pageSize: $pageSize, page: $page) {
    data { id listingDate event { %s } }
    totalResults
  }
}
"""

AREA_QUERIES = [
    # Used by the area pages on ra.co (ra.co/events/nl/amsterdam).
    ("GET_AREA", "query GET_AREA($a: String, $c: String) { area(areaUrlName: $a, countryUrlCode: $c) { id name } }"),
]


VAGUE_AREAS = {"all", "netherlands", "the netherlands", "nederland", "other", "elsewhere"}


def city_from_address(addr):
    """'Keizerstraat 101, 4811 HL, Breda, Netherlands' -> 'Breda'."""
    if not addr:
        return None
    m = re.search(r"\b\d{4}\s?[A-Z]{2}\b,?\s+([A-Za-z' .-]+)", addr)
    if m:
        city = re.sub(r"\s*(the\s+)?(netherlands|nederland)$", "", m.group(1).split(",")[0].strip(), flags=re.I)
        if city:
            return city
    parts = [x.strip() for x in addr.split(",") if x.strip()]
    parts = [x for x in parts if x.lower() not in ("netherlands", "nederland", "the netherlands", "nl")]
    return parts[-1] if len(parts) > 1 else None


def _headers(slug):
    return {
        "Content-Type": "application/json",
        "Referer": f"https://ra.co/events/{slug}",
        "Origin": "https://ra.co",
    }


def resolve_area(http, slug, log):
    """slug like 'nl/amsterdam' -> numeric area id (int) or None."""
    country, area = slug.split("/", 1)
    for name, q in AREA_QUERIES:
        try:
            data = http.post_json(URL, {"operationName": name, "query": q,
                                        "variables": {"a": area, "c": country}}, _headers(slug))
            a = (data.get("data") or {}).get("area")
            if a and a.get("id"):
                return int(a["id"])
            log(f"RA: {name} gaf geen id voor {slug}: {str(data)[:200]}")
        except Exception as e:  # noqa: BLE001
            log(f"RA: {name} mislukt voor {slug}: {e}")
    # Fallback: read the id out of the area page HTML.
    try:
        html = http.get(f"https://ra.co/events/{slug}").text
        m = re.search(r'"area"\s*:\s*\{[^{}]*?"id"\s*:\s*"?(\d+)', html) or \
            re.search(r'"areaId"\s*:\s*"?(\d+)', html)
        if m:
            return int(m.group(1))
        log(f"RA: geen area-id gevonden in HTML van {slug}")
    except Exception as e:  # noqa: BLE001
        log(f"RA: areapagina {slug} mislukt: {e}")
    return None


def _fetch_listings(http, area_id, slug, start, end, fields, log):
    out, page, size = [], 1, 50
    while True:
        payload = {
            "operationName": "GET_EVENT_LISTINGS",
            "query": LISTINGS_QUERY % fields,
            "variables": {
                "filters": {
                    "areas": {"eq": area_id},
                    "listingDate": {
                        "gte": start.strftime("%Y-%m-%dT00:00:00.000Z"),
                        "lte": end.strftime("%Y-%m-%dT23:59:59.999Z"),
                    },
                },
                "pageSize": size,
                "page": page,
            },
        }
        data = http.post_json(URL, payload, _headers(slug))
        if data.get("errors"):
            raise ValueError(f"GraphQL-fout: {str(data['errors'])[:300]}")
        block = data["data"]["eventListings"]
        rows = block.get("data") or []
        out.extend(rows)
        total = block.get("totalResults") or 0
        if not rows or page * size >= total or page > 40:
            break
        page += 1
    return out


def scrape(http, cfg, log):
    days = cfg.get("days_ahead", 60)
    start = datetime.now()
    end = start + timedelta(days=days)
    events, seen = [], set()
    fields = LISTING_FIELDS_RICH
    for area in cfg["ra"]["areas"]:
        slug = area["slug"]
        area_id = area.get("id") or resolve_area(http, slug, log)
        if not area_id:
            continue
        log(f"RA: {slug} = area {area_id}")
        try:
            rows = _fetch_listings(http, area_id, slug, start, end, fields, log)
        except Exception as e:  # noqa: BLE001
            if fields is LISTING_FIELDS_RICH:
                log(f"RA: uitgebreide query faalt ({e}); terug naar minimale query")
                fields = LISTING_FIELDS_MIN
                try:
                    rows = _fetch_listings(http, area_id, slug, start, end, fields, log)
                except Exception as e2:  # noqa: BLE001
                    log(f"RA: {slug} mislukt: {e2}")
                    continue
            else:
                log(f"RA: {slug} mislukt: {e}")
                continue
        n = 0
        for row in rows:
            ev = row.get("event") or {}
            if not ev.get("id") or ev["id"] in seen:
                continue
            seen.add(ev["id"])
            st = parse_dt(ev.get("startTime")) or parse_dt(ev.get("date")) or parse_dt(row.get("listingDate"))
            if not st:
                continue
            venue = ev.get("venue") or {}
            # The address is more precise than RA's area (Alkmaar falls under "Amsterdam").
            city = city_from_address(venue.get("address"))
            if not city:
                city = (venue.get("area") or {}).get("name") or area.get("city")
                if city and city.lower() in VAGUE_AREAS:
                    city = None
            loc = venue.get("location") or {}
            events.append(make_event(
                title=ev.get("title"),
                start=st,
                end=parse_dt(ev.get("endTime")),
                venue=venue.get("name"),
                address=venue.get("address"),
                city=city,
                lat=loc.get("latitude"),
                lon=loc.get("longitude"),
                artists=[a.get("name") for a in ev.get("artists") or []],
                genres=[g.get("name") for g in ev.get("genres") or [] if g.get("name")],
                image=ev.get("flyerFront"),
                venue_url=venue.get("website"),
                promoters=[{"id": p.get("id"), "name": p.get("name"), "url": "https://ra.co" + p["contentUrl"] if p.get("contentUrl") else None,
                            "instagram": next((s.get("link") for s in p.get("socialMediaLinks") or [] if s.get("platform") == "INSTAGRAM"), None),
                            "website": p.get("website") or None, "followers": p.get("followerCount"),
                            "area": (p.get("area") or {}).get("name")} for p in ev.get("promoters") or [] if p.get("name")],
                attending=ev.get("attending"),
                source="Resident Advisor",
                url="https://ra.co" + ev["contentUrl"] if ev.get("contentUrl") else "https://ra.co",
            ))
            n += 1
        log(f"RA: {slug}: {n} events")
    return events
