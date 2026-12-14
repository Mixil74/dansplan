"""Test a website as event source and, if usable, append it to config.yaml.

    python -m scraper.add_source --url https://club.nl/agenda --name "Club" [--city Utrecht] [--kind club]

Writes a Markdown report to --report (used as GitHub issue comment).
Exit code 0 = added, 1 = not usable, 2 = already present.
"""
import argparse
import json
import os
import re
from collections import Counter
from urllib.parse import urlparse

import yaml

from .common import Http
from .sources.jsonld import _links, extract_events, to_event

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "config.yaml")


def insert_into_jsonld(path, block):
    """Put the new source at the end of the jsonld_sources list, before any later top-level section."""
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")
    start = next(i for i, l in enumerate(lines) if l.startswith("jsonld_sources:"))
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if re.match(r"[A-Za-z_]+:", lines[i]):
            end = i
            break
    while end > start + 1 and (not lines[end - 1].strip() or lines[end - 1].startswith("#")):
        end -= 1  # keep the comment block that belongs to the next section with it
    lines[end:end] = block
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def find_detail_pattern(http, soup, url, log):
    """Look for a link pattern whose pages carry Event JSON-LD. Returns (regex, sample_events)."""
    host = urlparse(url).netloc
    groups = Counter()
    for link in _links(soup, url, re.compile(re.escape(host))):
        path = urlparse(link).path
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 2 and link.rstrip("/") != url.rstrip("/"):
            groups["/" + "/".join(parts[:-1]) + "/"] += 1
    for prefix, n in groups.most_common(6):
        if n < 3:
            break
        rx = re.escape(host + prefix) + r"[^/?#]+/?$"
        samples = _links(soup, url, re.compile(rx))[:2]
        found = []
        for s in samples:
            try:
                objs, _ = extract_events(http.get(s).text)
            except Exception as e:  # noqa: BLE001
                log(f"- {s}: ophalen mislukt ({e})")
                continue
            found.extend(objs[:1])
        log(f"- linkpatroon `{prefix}*` ({n} links): {len(found)} van {len(samples)} voorbeeldpagina's met eventgegevens")
        if found:
            return rx, found
    return None, []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--city", default="")
    ap.add_argument("--kind", default="club", choices=["club", "festival"])
    ap.add_argument("--report", default="report.md")
    ap.add_argument("--dry-run", action="store_true", help="alleen testen, config.yaml niet aanpassen")
    a = ap.parse_args()

    lines = []
    log = lines.append
    url = a.url.strip()
    name = a.name.strip() or urlparse(url).netloc
    code = 1

    with open(CONFIG, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    existing = {s["name"].lower() for s in cfg.get("jsonld_sources", [])} | {"resident advisor"}
    if name.lower() in existing or any(url in json.dumps(s) for s in cfg.get("jsonld_sources", [])):
        log(f"**{name}** staat al in de lijst. Niets veranderd.")
        code = 2
    else:
        http = Http(delay=1)
        try:
            r = http.s.get(url, timeout=25)
        except Exception as e:  # noqa: BLE001
            r = None
            log(f"Kon {url} niet openen: {e}")
        if r is not None and r.status_code >= 400:
            log(f"{url} gaf foutcode {r.status_code}"
                + (" (de site blokkeert waarschijnlijk verzoeken van GitHub)." if r.status_code in (401, 403, 429) else "."))
        elif r is not None:
            objs, soup = extract_events(r.text)
            src = {"name": name, "kind": a.kind, "city": a.city or None}
            follow = None
            if objs:
                log(f"De pagina zelf bevat {len(objs)} events.")
                sample = objs
            else:
                log("Geen eventgegevens op de pagina zelf; links naar losse eventpagina's proberen:")
                follow, sample = find_detail_pattern(http, soup, url, log)
            usable = [e for e in (to_event(o, src, url) for o in sample) if e]
            if usable:
                block = ["", f"  - name: {json.dumps(name, ensure_ascii=False)}",
                         f"    site: {url}", f"    kind: {a.kind}"]
                if not follow and a.kind == "club":
                    block.append(f"    venue_url: {url}")  # a club's own agenda page
                if a.city:
                    block.append(f"    city: {json.dumps(a.city, ensure_ascii=False)}")
                block += ["    listing_urls:", f"      - {url}"]
                if follow:
                    block += [f"    follow: '{follow}'", "    always_follow: true", "    max_details: 100"]
                if a.dry_run:
                    print("BLOK:\n" + "\n".join(block))
                else:
                    insert_into_jsonld(CONFIG, block)
                ex = usable[0]
                log("")
                log(f"Toegevoegd. Voorbeeld: **{ex['title']}** op {ex['date']}"
                    f"{', ' + ex['venue'] if ex.get('venue') else ''}{', ' + ex['city'] if ex.get('city') else ''}.")
                log("De agenda wordt nu opnieuw opgehaald; over een paar minuten staat het op de kaart.")
                code = 0
            else:
                log("")
                log("Geen bruikbare eventgegevens gevonden. Deze site heeft een eigen scraper nodig.")
    with open(a.report, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    raise SystemExit(code)


if __name__ == "__main__":
    main()
