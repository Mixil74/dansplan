import hashlib
import html
import re
import time
import unicodedata
from datetime import date, datetime, timedelta

import requests

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept-Language": "nl-NL,nl;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


class Http:
    """Small wrapper: one session, a polite delay per host, and a log of failures."""

    def __init__(self, delay=1.0, timeout=25):
        self.s = requests.Session()
        self.s.headers.update(BROWSER_HEADERS)
        self.delay = delay
        self.timeout = timeout
        self._last = {}

    def _wait(self, url):
        host = re.sub(r"^https?://([^/]+).*", r"\1", url)
        last = self._last.get(host, 0)
        gap = time.time() - last
        if gap < self.delay:
            time.sleep(self.delay - gap)
        self._last[host] = time.time()

    def get(self, url, **kw):
        self._wait(url)
        r = self.s.get(url, timeout=self.timeout, **kw)
        r.raise_for_status()
        return r

    def post_json(self, url, payload, headers=None):
        self._wait(url)
        r = self.s.post(url, json=payload, headers=headers or {}, timeout=self.timeout)
        r.raise_for_status()
        return r.json()


def norm(text):
    """Lowercase, strip accents and punctuation: for matching, not display."""
    if not text:
        return ""
    t = unicodedata.normalize("NFKD", str(text))
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^a-z0-9 ]+", " ", t.lower())
    return re.sub(r"\s+", " ", t).strip()


def parse_dt(value):
    """Parse the date formats we meet (ISO with/without time/zone). Returns naive local datetime or None."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    v = str(value).strip()
    v = v.replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            d = datetime.fromisoformat(v) if fmt is None else datetime.strptime(v, fmt)
            if d.tzinfo is not None:
                # Convert to Amsterdam wall-clock time (CET/CEST) without extra deps.
                from zoneinfo import ZoneInfo
                d = d.astimezone(ZoneInfo("Europe/Amsterdam")).replace(tzinfo=None)
            return d
        except ValueError:
            continue
    return None


def make_event(**kw):
    """Build a normalised event dict. Required: title, start (datetime), source, url."""
    start = kw["start"]
    end = kw.get("end")
    # A night that ends at 06:00 the next morning belongs to its start date.
    # Only spans longer than ~30 hours count as multi-day (festivals).
    if end and end > start and (end - start) > timedelta(hours=30):
        end_date = end.date()
    else:
        end_date = start.date()
    ev = {
        "title": html.unescape(kw.get("title") or "").strip(),
        "date": start.date().isoformat(),
        "end_date": end_date.isoformat(),
        "start": start.isoformat(timespec="minutes") if kw.get("has_time", True) else None,
        "end": end.isoformat(timespec="minutes") if end and kw.get("has_time", True) else None,
        "venue": (kw.get("venue") or "").strip() or None,
        "address": (kw.get("address") or "").strip() or None,
        "city": clean_city(kw.get("city"), kw.get("venue")),
        "lat": kw.get("lat"),
        "lon": kw.get("lon"),
        "kind": kw.get("kind") or "club",
        "artists": [a for a in (kw.get("artists") or []) if a][:40],
        "genres": kw.get("genres") or [],
        "image": kw.get("image"),
        "venue_url": clean_url(kw.get("venue_url")),
        "promoters": kw.get("promoters") or [],
        "attending": kw.get("attending"),
        "sources": [{"name": kw["source"], "url": kw["url"]}],
    }
    if (end_date - start.date()).days >= 1 or "festival" in norm(ev["title"]):
        ev["kind"] = "festival"
    return ev


def clean_city(city, venue=None):
    """'Amsterdam 1043AN' -> 'Amsterdam'; 'Pier 14; Binnenstad Amsterdam; Netherlands' -> 'Amsterdam';
    venue 'Ruis Alkmaar' with city 'Amsterdam' -> 'Alkmaar'."""
    from .cities import lookup_city
    c = (city or "").strip()
    c = re.sub(r"\b\d{4}\s?[A-Za-z]{2}\b", "", c)
    parts = [p.strip() for p in re.split(r"[;,]", c) if p.strip()]
    parts = [p for p in parts if p.lower() not in ("netherlands", "nederland", "the netherlands", "nl")]
    known = [lookup_city(p) or lookup_city(p.split()[-1]) for p in parts]
    known = [k for k in known if k]
    c = known[0][0] if known else (parts[-1] if parts else "")
    # A venue named after its town ("Ruis Alkmaar") beats a vague region name.
    if venue:
        tail = lookup_city(venue.strip().split()[-1]) if venue.strip() else None
        if tail and tail[0] != c and len(venue.split()) > 1:
            c = tail[0]
    return c.strip() or None


def clean_url(u):
    if not u or not isinstance(u, str):
        return None
    u = u.strip()
    if not u:
        return None
    if not re.match(r"^https?://", u):
        u = "https://" + u.lstrip("/")
    return u


def event_id(ev):
    base = f"{ev['date']}|{norm(ev['venue'] or ev['city'] or '')}|{norm(ev['title'])}"
    return hashlib.sha1(base.encode()).hexdigest()[:12]
