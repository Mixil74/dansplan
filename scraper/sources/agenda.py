"""Venue websites without machine-readable event data: a language model reads the agenda page.

Per site (config `agenda_sites`): find the agenda page from the homepage (or use `agenda:` when given),
take the visible text, and let Gemini list the dance nights in it. Results are cached per page
in data/agenda_cache.json and only re-read when the page text changes.
"""
import hashlib
import json
import os
import re
import time
from datetime import date, datetime, timedelta
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from ..common import make_event, parse_dt
from . import instagram as ig

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CACHE = os.path.join(ROOT, "data", "agenda_cache.json")
AGENDA_WORDS = re.compile(r"agenda|events?\b|program(ma|me)?|calendar|kalender|tickets?|line-?up|what.?s.?on|upcoming|nights?\b|club", re.I)
MAX_TEXT = 14000

PROMPT = """Hieronder staat de tekst van de agendapagina van {name} ({city}). Vandaag is het {today} ({weekday}).

Maak een lijst van de komende avonden en feesten met DJ's of elektronische muziek (club, house, techno, disco,
DJ-café, rave, dance). Laat concerten met bands, theater, quiz, film, markten, workshops en diners zonder DJ weg.
Alleen datums vanaf vandaag tot {until}. Een datum zonder jaar is de eerstvolgende keer dat die datum valt.
Verzin niets: staat er geen datum, laat het event weg.

Antwoord alleen met JSON: een lijst met per feest
{{"date": "JJJJ-MM-DD", "start": "UU:MM of null", "end": "UU:MM of null", "title": "...",
  "artists": ["..."], "kind": "club" of "festival", "url": "link naar het event als die in de tekst staat, anders null",
  "venue": "zaal als het niet {name} zelf is, anders null"}}
Geen feesten gevonden? Antwoord dan met [].

Links op de pagina (tekst -> adres):
{links}

Tekst:
{text}"""


def _load():
    try:
        with open(CACHE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(c):
    cutoff = time.time() - 60 * 86400
    c = {k: v for k, v in c.items() if v.get("t", 0) > cutoff}
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False, indent=0)


def _page(http, url):
    r = http.s.get(url, timeout=25)
    r.raise_for_status()
    return r.url, BeautifulSoup(r.text, "html.parser")


_BROWSER = None


def _rendered(url, log):
    """The page after JavaScript has run (headless Chromium), for agendas that load client-side.
    Returns a soup, or None when no browser is available."""
    global _BROWSER
    try:
        if _BROWSER is None:
            from playwright.sync_api import sync_playwright
            _BROWSER = sync_playwright().start().chromium.launch()
        page = _BROWSER.new_page(user_agent="Mozilla/5.0 (compatible; dansplan-agenda/1.0; +https://mixil74.github.io/dansplan/)")
        try:
            page.goto(url, wait_until="networkidle", timeout=30000)
            page.wait_for_timeout(1500)
            return page.url, BeautifulSoup(page.content(), "html.parser")
        finally:
            page.close()
    except Exception as e:  # noqa: BLE001
        log(f"agenda: browser voor {url} mislukt: {type(e).__name__}: {str(e)[:120]}")
        return None


def find_agenda(http, site, log):
    """The homepage link that most looks like the agenda; the homepage itself if none."""
    final, soup = _page(http, site)
    host = urlparse(final).netloc.removeprefix("www.")
    best, score = None, 0
    for a in soup.find_all("a", href=True):
        href = urljoin(final, a["href"])
        if urlparse(href).netloc.removeprefix("www.") != host or href.rstrip("/") == final.rstrip("/"):
            continue
        txt = a.get_text(" ", strip=True)
        s = (3 if AGENDA_WORDS.search(txt) else 0) + (2 if AGENDA_WORDS.search(urlparse(href).path) else 0)
        if s > score:
            best, score = href, s
    return (best, None) if best else (final, soup)


def page_text(soup, base):
    for t in soup(["script", "style", "noscript", "svg", "footer", "form"]):
        t.decompose()
    text = re.sub(r"[ \t]+", " ", soup.get_text("\n", strip=True))
    text = re.sub(r"\n{2,}", "\n", text)
    links = []
    for a in soup.find_all("a", href=True):
        t = a.get_text(" ", strip=True)
        if t and len(t) < 120:
            links.append(f"{t} -> {urljoin(base, a['href'])}")
    return text[:MAX_TEXT], "\n".join(links[:150])


def scrape_site(http, site, cfg, cache, log, budget):
    name, city = site["name"], site.get("city") or ""
    agenda = site.get("agenda")
    soup = None
    if not agenda:
        agenda, soup = find_agenda(http, site["url"], log)
    if soup is None:
        agenda, soup = _page(http, agenda)
    text, links = page_text(soup, agenda)
    if len(text) < 300 or site.get("render"):
        r = _rendered(agenda, log)
        if r:
            agenda, soup = r
            text, links = page_text(soup, agenda)
            log(f"agenda: {name}: met browser geladen ({len(text)} tekens)")
    if len(text) < 300:
        log(f"agenda: {name}: pagina bijna leeg ({len(text)} tekens), ook na JavaScript")
        return [], 0
    h = hashlib.sha1(text.encode()).hexdigest()[:16]
    hit = cache.get(agenda)
    used = 0
    if hit and hit.get("h") == h and time.time() - hit.get("t", 0) < 7 * 86400:
        found = hit["e"]
    elif budget <= 0:
        found = hit["e"] if hit else []
    else:
        today = date.today()
        days = cfg.get("days_ahead", 60)
        prompt = PROMPT.format(name=name, city=city or "onbekend", today=today.isoformat(),
                               weekday=["maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag"][today.weekday()],
                               until=(today + timedelta(days=days)).isoformat(), links=links, text=text)
        found = ig.ask_model(prompt, http, log)
        used = 1
        if found is None:
            return ([], used) if not hit else (_events(site, agenda, hit["e"], cfg), used)
        if isinstance(found, dict):
            found = found.get("events") or found.get("feesten") or []
        cache[agenda] = {"h": h, "t": time.time(), "e": found}
    return _events(site, agenda, found, cfg), used


def _events(site, agenda, found, cfg):
    out = []
    today = date.today()
    until = today + timedelta(days=cfg.get("days_ahead", 60))
    for e in found or []:
        try:
            d = datetime.strptime(str(e.get("date")), "%Y-%m-%d").date()
        except (TypeError, ValueError):
            continue
        if d < today or d > until:
            continue
        start = parse_dt(f"{e['date']} {e['start']}") if e.get("start") else parse_dt(e["date"])
        end = None
        if e.get("end") and start:
            end = parse_dt(f"{e['date']} {e['end']}")
            if end and end <= start:
                end += timedelta(days=1)
        if not start:
            continue
        url = e.get("url") if str(e.get("url") or "").startswith("http") else agenda
        out.append(make_event(
            title=e.get("title") or ", ".join(e.get("artists") or [])[:80] or site["name"],
            start=start, end=end, has_time=bool(e.get("start")),
            venue=e.get("venue") or site.get("venue") or site["name"], city=site.get("city"),
            kind=e.get("kind") or site.get("kind") or "club", artists=e.get("artists") or [],
            venue_url=site.get("url"), source=site["name"], url=url,
        ))
    return out


def scrape(http, cfg, log):
    sites = [s for s in cfg.get("agenda_sites", []) if s.get("enabled", True) is not False]
    if not sites:
        return []
    if not os.environ.get("GEMINI_API_KEY"):
        log("agenda: overgeslagen (geen GEMINI_API_KEY)")
        return []
    cache = _load()
    budget = cfg.get("agenda_max_reads", 40)
    events = []
    for s in sites:
        try:
            got, used = scrape_site(http, s, cfg, cache, log, budget)
            budget -= used
            log(f"agenda: {s['name']}: {len(got)} feesten{' (gelezen door taalmodel)' if used else ''}")
            events.extend(got)
        except Exception as e:  # noqa: BLE001
            log(f"agenda: {s['name']}: {e}")
    _save(cache)
    return events
