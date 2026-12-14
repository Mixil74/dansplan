"""Print what a page looks like to the scraper: status, size, JSON-LD types, frequent link patterns."""
import re
import sys
from collections import Counter
from urllib.parse import urljoin, urlparse

from .common import Http
from .sources.jsonld import extract_events


def pattern(path):
    return re.sub(r"\d+", "N", re.sub(r"/[^/]+/?$", "/*", path)) if path.count("/") > 1 else path


DETAIL = re.compile(r"(followthebeat\.nl/festivals/[^/#]+/$|djguide\.nl/party\.p/\d+)")


def main(urls, depth=0):
    http = Http(delay=1)
    for url in urls:
        print("=" * 80, "\n", url)
        try:
            r = http.s.get(url, timeout=25)
        except Exception as e:  # noqa: BLE001
            print("  FOUT", e)
            continue
        html = r.text
        print(f"  status {r.status_code}, {len(html)} tekens, final url {r.url}")
        evs, soup = extract_events(html)
        print(f"  JSON-LD events: {len(evs)}; ld+json-tags: {html.count('ld+json')}; __NEXT_DATA__: {'__NEXT_DATA__' in html}; wp-json: {'wp-json' in html}")
        host = urlparse(r.url).netloc
        links = [urljoin(r.url, a["href"]) for a in soup.find_all("a", href=True)]
        own = [urlparse(l).path for l in links if urlparse(l).netloc == host]
        print("  linkpatronen:", Counter(pattern(p) for p in own).most_common(15))
        print("  voorbeelden:", [l for l in links if urlparse(l).netloc == host][20:45])
        for m in re.findall(r'(https?://[^"\']+(?:api|graphql|json|ajax)[^"\']*)', html)[:10]:
            print("  api-achtig:", m)
        print("  tekst:", re.sub(r"\s+", " ", soup.get_text(" "))[:600])
        if evs:
            import json
            print("  eerste event:", json.dumps(evs[0], ensure_ascii=False)[:1200])
        if depth == 0:
            det = [l for l in links if DETAIL.search(l)][:2]
            if det:
                print("  -> detailpagina's:", det)
                main(det, depth=1)


def ra_probe():
    """Which venue fields does RA's GraphQL expose? (website, links...)"""
    http = Http(delay=1)
    h = {"Content-Type": "application/json", "Referer": "https://ra.co/events/nl/amsterdam", "Origin": "https://ra.co"}
    q = """query Q($f: FilterInputDtoInput){ eventListings(filters:$f, pageSize:3, page:1){ data { event { title venue { id name } } } } }"""
    from datetime import datetime, timedelta
    d = datetime.now()
    data = http.post_json("https://ra.co/graphql", {"query": q, "variables": {"f": {"areas": {"eq": 29},
        "listingDate": {"gte": d.strftime("%Y-%m-%dT00:00:00.000Z"), "lte": (d + timedelta(days=3)).strftime("%Y-%m-%dT23:59:59.999Z")}}}}, h)
    vids = [r["event"]["venue"]["id"] for r in data["data"]["eventListings"]["data"] if r["event"].get("venue")]
    print("venue ids:", vids)
    for field in ["website", "url", "contentUrl", "blurb", "links { url }", "socialMediaLinks { link platform }", "address", "phone"]:
        res = http.post_json("https://ra.co/graphql", {"query": f'query V($id: ID!){{ venue(id:$id){{ id name {field} }} }}', "variables": {"id": vids[0]}}, h)
        print(f"  {field}: {str(res)[:300]}")
    intro = http.post_json("https://ra.co/graphql", {"query": '{ __type(name: "Venue") { fields { name } } }'}, h)
    print("introspectie:", str(intro)[:1500])


def ra_promoter_ids(ids):
    http = Http(delay=1)
    h = {"Content-Type": "application/json", "Referer": "https://ra.co/", "Origin": "https://ra.co"}
    for pid in ids.split(","):
        r = http.post_json("https://ra.co/graphql", {"query": '{ promoter(id: "%s") { id name instagram facebook website socialMediaLinks { link platform } } }' % pid}, h)
        print("PROMO", str(r)[:400])


def ra_venue_socials():
    http = Http(delay=1)
    h = {"Content-Type": "application/json", "Referer": "https://ra.co/", "Origin": "https://ra.co"}
    intro = http.post_json("https://ra.co/graphql", {"query": '{ __type(name: "Venue") { fields { name } } }'}, h)
    print("VENUE velden:", [f["name"] for f in ((intro.get("data") or {}).get("__type") or {}).get("fields") or []])
    from datetime import datetime, timedelta
    d = datetime.now()
    q = """query Q($f: FilterInputDtoInput){ eventListings(filters:$f, pageSize:6, page:1){ data { event { venue { id name } } } } }"""
    res = http.post_json("https://ra.co/graphql", {"query": q, "variables": {"f": {"areas": {"eq": 29},
        "listingDate": {"gte": d.strftime("%Y-%m-%dT00:00:00.000Z"), "lte": (d + timedelta(days=4)).strftime("%Y-%m-%dT23:59:59.999Z")}}}}, h)
    ids = {r["event"]["venue"]["id"] for r in res["data"]["eventListings"]["data"] if r["event"].get("venue")}
    for vid in list(ids)[:4]:
        for f in ["socialMediaLinks { link platform }", "instagram", "website"]:
            r = http.post_json("https://ra.co/graphql", {"query": '{ venue(id: "%s") { id name %s } }' % (vid, f)}, h)
            print("VENUE", str(r)[:300])


def ra_artist_probe():
    http = Http(delay=1)
    h = {"Content-Type": "application/json", "Referer": "https://ra.co/", "Origin": "https://ra.co"}
    intro = http.post_json("https://ra.co/graphql", {"query": '{ __type(name: "Artist") { fields { name type { name kind ofType { name } } } } }'}, h)
    fields = ((intro.get("data") or {}).get("__type") or {}).get("fields") or []
    print("ARTIST velden:", [(f["name"], (f["type"].get("name") or (f["type"].get("ofType") or {}).get("name"))) for f in fields])
    from datetime import datetime, timedelta
    d = datetime.now()
    q = """query Q($f: FilterInputDtoInput){ eventListings(filters:$f, pageSize:5, page:1){ data { event { artists { id name } } } } }"""
    res = http.post_json("https://ra.co/graphql", {"query": q, "variables": {"f": {"areas": {"eq": 29},
        "listingDate": {"gte": d.strftime("%Y-%m-%dT00:00:00.000Z"), "lte": (d + timedelta(days=5)).strftime("%Y-%m-%dT23:59:59.999Z")}}}}, h)
    arts = [a for r in res["data"]["eventListings"]["data"] for a in r["event"]["artists"]][:6]
    cand = [f["name"] for f in fields if any(k in f["name"].lower() for k in ("book", "agent", "manage", "contact", "social", "instagram", "website", "label", "country", "area"))]
    print("KANDIDAATVELDEN:", cand)
    for a in arts:
        for f in cand:
            r = http.post_json("https://ra.co/graphql", {"query": '{ artist(id: "%s") { name %s } }' % (a["id"], f)}, h)
            if "errors" in r:
                r2 = http.post_json("https://ra.co/graphql", {"query": '{ artist(id: "%s") { name %s { __typename } } }' % (a["id"], f)}, h)
                print("ART", a["name"], f, str(r2)[:250])
            else:
                print("ART", a["name"], f, str(r)[:250])


def ra_promoters():
    """Which promoter fields does RA expose, and who promotes in NL?"""
    http = Http(delay=1)
    h = {"Content-Type": "application/json", "Referer": "https://ra.co/events/nl/amsterdam", "Origin": "https://ra.co"}
    for t in ["Promoter", "Event"]:
        intro = http.post_json("https://ra.co/graphql", {"query": '{ __type(name: "%s") { fields { name type { name kind ofType { name } } } } }' % t}, h)
        print(t, "velden:", [f["name"] for f in ((intro.get("data") or {}).get("__type") or {}).get("fields") or []] or str(intro)[:400])
    from datetime import datetime, timedelta
    d = datetime.now()
    q = """query Q($f: FilterInputDtoInput){ eventListings(filters:$f, pageSize:5, page:1){ data { event { title promoters { id name contentUrl } } } } }"""
    res = http.post_json("https://ra.co/graphql", {"query": q, "variables": {"f": {"areas": {"eq": 29},
        "listingDate": {"gte": d.strftime("%Y-%m-%dT00:00:00.000Z"), "lte": (d + timedelta(days=5)).strftime("%Y-%m-%dT23:59:59.999Z")}}}}, h)
    print("promoters:", str(res)[:1500])
    for f in ["website", "blurb", "socialMediaLinks { link platform }", "links { url type }", "area { name }", "followerCount"]:
        r = http.post_json("https://ra.co/graphql", {"query": '{ promoter(id: "8484") { id name %s } }' % f}, h)
        print(f"  promoter.{f}: {str(r)[:300]}")


if __name__ == "__main__":
    if sys.argv[1:] == ["ra-artist-probe"]:
        ra_artist_probe()
    elif sys.argv[1:] == ["ra-venue-socials"]:
        ra_venue_socials()
    elif sys.argv[1:2] == ["ra-promoter-ids"]:
        ra_promoter_ids(sys.argv[2])
    elif sys.argv[1:] == ["ra-promoters"]:
        ra_promoters()
    elif sys.argv[1:] == ["ra-venue"]:
        ra_probe()
    else:
        main(sys.argv[1:])
