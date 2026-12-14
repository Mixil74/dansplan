"""Offline tests: parsers and merging on fake data. Run: python -m pytest tests -q"""
import json
from datetime import datetime, timedelta

from scraper.common import make_event
from scraper.dedupe import merge
from scraper.sources import jsonld, ra

D = (datetime.now() + timedelta(days=3)).replace(hour=23, minute=0, second=0, microsecond=0)
DS = D.strftime("%Y-%m-%d")


class FakeHttp:
    def __init__(self, pages=None, gql=None):
        self.pages = pages or {}
        self.gql = gql
        self.posts = []

    def get(self, url, **kw):
        class R:  # noqa: N801
            text = self.pages.get(url, "<html></html>")
        return R()

    def post_json(self, url, payload, headers=None):
        self.posts.append(payload)
        return self.gql(payload)


def test_jsonld_listing_and_detail():
    listing = '<html><a href="/party/123:Foo">x</a><a href="/news/1">n</a></html>'
    detail = f"""<script type="application/ld+json">{json.dumps({
        "@context": "https://schema.org", "@type": "MusicEvent", "name": "Foo Night",
        "startDate": f"{DS}T23:00:00+01:00", "endDate": (D + timedelta(hours=7)).strftime("%Y-%m-%dT%H:%M:%S+01:00"),
        "location": {"@type": "Place", "name": "Shelter",
                     "address": {"streetAddress": "Overhoeksplein 3", "addressLocality": "Amsterdam", "addressCountry": "NL"}},
        "performer": [{"@type": "Person", "name": "DVS1"}, {"name": "Sandrien"}]})}</script>"""
    http = FakeHttp({"https://partyflock.nl/agenda": listing, "https://partyflock.nl/party/123:Foo": detail})
    src = {"name": "Partyflock", "listing_urls": ["https://partyflock.nl/agenda"], "follow": r"partyflock\.nl/party/\d+"}
    evs = jsonld.scrape_source(http, src, {"days_ahead": 30}, print)
    assert len(evs) == 1
    e = evs[0]
    assert e["title"] == "Foo Night" and e["venue"] == "Shelter" and e["city"] == "Amsterdam"
    assert e["date"] == DS and e["end_date"] == DS  # night that ends next morning stays one date
    assert e["artists"] == ["DVS1", "Sandrien"]
    assert e["kind"] == "club"


def test_jsonld_graph_and_foreign_country_skipped():
    blob = {"@graph": [
        {"@type": "Festival", "name": "Big Fest", "startDate": DS,
         "endDate": (D + timedelta(days=2)).strftime("%Y-%m-%d"),
         "location": {"name": "Terrein", "address": {"addressLocality": "Biddinghuizen", "addressCountry": "Nederland"}}},
        {"@type": "Event", "name": "Berlin Thing", "startDate": DS,
         "location": {"name": "Berghain", "address": {"addressLocality": "Berlin", "addressCountry": "DE"}}},
    ]}
    html = f'<script type="application/ld+json">{json.dumps(blob)}</script>'
    http = FakeHttp({"https://x.nl/a": html})
    evs = jsonld.scrape_source(http, {"name": "X", "listing_urls": ["https://x.nl/a"]}, {"days_ahead": 30}, print)
    assert [e["title"] for e in evs] == ["Big Fest"]
    assert evs[0]["kind"] == "festival" and evs[0]["end_date"] > evs[0]["date"]
    assert evs[0]["start"] is None  # date-only input: no fake 00:00 time


def test_ra_rich_then_fallback():
    calls = {"n": 0}

    def gql(p):
        if p["operationName"] == "GET_AREA":
            return {"data": {"area": {"id": "29", "name": "Amsterdam"}}}
        calls["n"] += 1
        if "location" in p["query"]:
            return {"errors": [{"message": "Cannot query field location"}]}
        return {"data": {"eventListings": {"totalResults": 1, "data": [{"id": "1", "listingDate": DS, "event": {
            "id": "999", "date": f"{DS}T00:00:00.000", "startTime": f"{DS}T23:00:00.000",
            "endTime": (D + timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%S.000"),
            "title": "Foo Night", "contentUrl": "/events/999", "attending": 50,
            "artists": [{"name": "DVS1"}], "venue": {"name": "Shelter", "contentUrl": "/clubs/1"}}}]}}}

    http = FakeHttp(gql=gql)
    evs = ra.scrape(http, {"days_ahead": 30, "ra": {"areas": [{"slug": "nl/amsterdam", "city": "Amsterdam"}]}}, print)
    assert len(evs) == 1 and evs[0]["sources"][0]["url"] == "https://ra.co/events/999" and evs[0]["city"] == "Amsterdam"
    assert evs[0]["start"].endswith("23:00")


def test_merge_same_party_from_two_sites():
    a = make_event(title="Shelter: DVS1", start=D, venue="Shelter", city="Amsterdam", artists=["DVS1", "Sandrien"],
                   source="Resident Advisor", url="https://ra.co/events/1", lat=52.3843, lon=4.9025)
    b = make_event(title="Shelter", start=D, venue="Shelter Amsterdam", city="Amsterdam", artists=["Sandrien", "DVS1", "X"],
                   source="Partyflock", url="https://partyflock.nl/party/1", lat=52.3842, lon=4.9026)
    c = make_event(title="Other party", start=D, venue="Garage Noord", city="Amsterdam", source="Partyflock",
                   url="https://partyflock.nl/party/2", lat=52.39, lon=4.92)
    out = merge([b, a, c])
    assert len(out) == 2
    m = next(e for e in out if "Shelter" in e["title"])
    assert m["title"] == "Shelter: DVS1"  # RA wins
    assert {s["name"] for s in m["sources"]} == {"Resident Advisor", "Partyflock"}
    assert "X" in m["artists"]


def test_listing_expand_and_detail_cache():
    ev = {"@type": "Event", "additionalType": "https://schema.org/MusicFestival", "name": "Fest",
          "startDate": f"{DS}T12:00:00+01:00", "endDate": (D + timedelta(days=1)).strftime("%Y-%m-%dT23:00:00+01:00"),
          "description": "lang verhaal",
          "location": {"@type": "Place", "name": "Ahoy", "address": {"addressLocality": "Rotterdam", "addressCountry": "NL"}}}
    pages = {
        "https://f.nl/provincies/": '<a href="/provincies/zuid-holland/">zh</a>',
        "https://f.nl/provincies/zuid-holland/": '<a href="/festivals/fest/">f</a>',
        "https://f.nl/festivals/fest/": f'<script type="application/ld+json">{json.dumps(ev)}</script>',
    }
    http = FakeHttp(pages)
    src = {"name": "FTB", "kind": "festival", "listing_urls": ["https://f.nl/provincies/"],
           "listing_expand": r"f\.nl/provincies/[^/]+/$", "follow": r"f\.nl/festivals/[^/]+/$", "always_follow": True}
    cache = {}
    evs = jsonld.scrape_source(http, src, {"days_ahead": 30}, print, cache)
    assert [e["title"] for e in evs] == ["Fest"] and evs[0]["kind"] == "festival"
    assert cache["https://f.nl/festivals/fest/"]["o"][0]["description"] == "lang verhaal"
    http.pages.pop("https://f.nl/festivals/fest/")  # second run must come from cache
    evs2 = jsonld.scrape_source(http, src, {"days_ahead": 30}, print, cache)
    assert [e["title"] for e in evs2] == ["Fest"]


def test_geocoder_falls_back_to_town_and_retries_errors(tmp_path, monkeypatch):
    import scraper.geo as geo
    monkeypatch.setattr(geo.time, "sleep", lambda s: None)
    answers = {}

    class Resp:
        def __init__(self, data, fail=False):
            self.data, self.fail = data, fail
        def raise_for_status(self):
            if self.fail:
                raise RuntimeError("503 first byte timeout")
        def json(self):
            return self.data

    class Sess:
        def get(self, url, params=None, **kw):
            return answers.get(params["q"], Resp([]))

    class H:
        s = Sess()

    g = geo.Geocoder(str(tmp_path / "v.json"), H(), "test", log=print)
    answers["Julianadorp, Nederland"] = Resp([{"lat": "52.90", "lon": "4.73"}])
    ev = {"venue": "Evenemententerrein Julianadorp", "city": "Julianadorp", "lat": None, "lon": None}
    g.locate(ev)
    assert ev["lat"] == 52.90 and ev.get("approx")

    # Timeout on the venue lookup must not be cached as a miss.
    answers["De Roost, Erp"] = Resp(None, fail=True)
    ev2 = {"venue": "De Roost", "city": "Erp", "lat": None, "lon": None}
    g.locate(ev2)
    assert "de roost|erp" not in g.cache


def test_add_source_finds_detail_pattern(tmp_path, monkeypatch):
    import shutil
    import scraper.add_source as add
    cfg = tmp_path / "config.yaml"
    shutil.copy(add.CONFIG, cfg)
    monkeypatch.setattr(add, "CONFIG", str(cfg))
    ev = {"@type": "Event", "name": "Clubnacht", "startDate": f"{DS}T23:00:00+01:00",
          "location": {"name": "Club X", "address": {"addressLocality": "Utrecht"}}}
    detail = f'<script type="application/ld+json">{json.dumps(ev)}</script>'
    pages = {f"https://clubx.nl/events/n{i}/": detail for i in range(4)}
    listing = "".join(f'<a href="/events/n{i}/">e</a>' for i in range(4)) + '<a href="/over/team/">x</a>'

    class R:
        def __init__(self, t): self.text, self.status_code = t, 200

    class FH:
        def __init__(self, *a, **k):
            self.s = self
        def get(self, url, **kw):
            return R(listing if url == "https://clubx.nl/agenda" else pages.get(url, ""))

    monkeypatch.setattr(add, "Http", FH)
    monkeypatch.setattr("sys.argv", ["x", "--url", "https://clubx.nl/agenda", "--name", "Club X",
                                     "--city", "Utrecht", "--report", str(tmp_path / "r.md")])
    import pytest
    with pytest.raises(SystemExit) as e:
        add.main()
    assert e.value.code == 0
    import yaml
    srcs = yaml.safe_load(cfg.read_text())["jsonld_sources"]
    new = srcs[-1]
    assert new["name"] == "Club X" and "events" in new["follow"] and new["city"] == "Utrecht"


def test_agenda_reader_events_and_links():
    from datetime import date, timedelta
    from bs4 import BeautifulSoup
    from scraper.sources import agenda
    soup = BeautifulSoup('<html><body><nav><a href="/agenda">Agenda</a></nav><h1>Fri</h1>'
                         '<a href="/e/1">Night with DJ X</a><script>x()</script></body></html>', "html.parser")
    text, links = agenda.page_text(soup, "https://club.nl/agenda")
    assert "Night with DJ X" in text and "x()" not in text
    assert "https://club.nl/e/1" in links
    d = (date.today() + timedelta(days=3)).isoformat()
    old = (date.today() - timedelta(days=3)).isoformat()
    site = {"name": "Club X", "url": "https://club.nl", "city": "Amsterdam"}
    evs = agenda._events(site, "https://club.nl/agenda", [
        {"date": d, "start": "23:00", "end": "05:00", "title": "Night", "artists": ["DJ X"], "url": "https://club.nl/e/1"},
        {"date": old, "title": "Past"}, {"date": "no date", "title": "Bad"}], {"days_ahead": 60})
    assert len(evs) == 1 and evs[0]["venue"] == "Club X" and evs[0]["sources"][0]["url"] == "https://club.nl/e/1"
    assert evs[0]["date"] == d
