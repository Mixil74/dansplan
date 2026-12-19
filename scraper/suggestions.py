"""The agent behind the suggestion box: reads new submissions, judges them, adds the good ones.

Submissions live in a Google Sheet behind tools/brievenbus.gs (SUGGEST_URL + SUGGEST_KEY).
- A website: a language model judges whether it's about dance parties in NL/BE. If so, the
  agenda is tested (scraper.add_source); if that can't be read, its Instagram account is used.
- An Instagram account: bio and recent captions via the Graph API, judged the same way.
Writes changes to config.yaml; the workflow commits them and starts a scrape.
"""
import json
import os
import re
import subprocess
import sys
from datetime import date
from urllib.parse import urlparse

import requests
import yaml
from bs4 import BeautifulSoup

from .common import Http
from .config_edit import insert_ig_account
from .find_instagram import SKIP
from .sources import instagram as ig

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "config.yaml")
MAX_PER_RUN = 10

JUDGE = """Je beoordeelt een inzending voor Dansplan, een kaart met dansfeesten in Nederland, België en het Duitse grensgebied (tot en met Keulen, Düsseldorf, het Ruhrgebied, Münster en Osnabrück)
(clubnachten, raves, festivals, DJ-cafés en collectieven met elektronische muziek: techno, house, disco, drum & bass enz.).

Inzending: {input}
Toelichting van de inzender: {note}

Wat we over de bron weten:
{facts}

Beslis of deze bron feesten in NL, BE of het Duitse grensgebied aankondigt die op Dansplan horen. Concertzalen met vooral bandjes,
restaurants, kroegen zonder DJ-avonden, artiesten zelf, boekingskantoren, platenlabels en spam horen er niet op.
Antwoord alleen met JSON:
{{"relevant": true/false, "reason": "one short sentence in English",
  "name": "naam van de club/het collectief", "city": "plaats of null",
  "venue": "naam van de vaste zaal als het één locatie is, anders null",
  "kind": "club" | "festival" | "collectief" | "dj-cafe" | "anders"}}"""


def log(msg):
    print(msg, flush=True)


class Box:
    def __init__(self):
        self.url = os.environ.get("SUGGEST_URL", "").strip() or self._from_site()
        self.key = os.environ.get("SUGGEST_KEY", "").strip()

    @staticmethod
    def _from_site():
        """The mailbox address is public anyway: it sits in site/settings.js for the form."""
        try:
            with open(os.path.join(ROOT, "site", "settings.js"), encoding="utf-8") as f:
                m = re.search(r'suggestUrl:\s*"([^"]*)"', f.read())
            return m.group(1).strip() if m else ""
        except OSError:
            return ""

    def ok(self):
        return bool(self.url and self.key)

    def pending(self):
        r = requests.get(self.url, params={"key": self.key, "action": "list"}, timeout=30)
        try:
            return r.json()
        except ValueError:
            raise RuntimeError(f"brievenbus gaf geen JSON: {r.text[:200]!r}") from None

    def mark(self, row, status, note):
        log(f"  -> rij {row}: {status}: {note}")
        requests.get(self.url, params={"key": self.key, "action": "mark", "row": row,
                                       "status": status, "note": note[:480]}, timeout=30)


def classify(text):
    """('instagram', handle) or ('web', url) or (None, None)."""
    t = text.strip().strip("<>").strip()
    m = re.search(r"instagram\.com/([A-Za-z0-9_.]{1,30})", t)
    if m:
        if m.group(1).lower() in SKIP:
            return None, None  # a link to a single post or reel, not an account
        return "instagram", m.group(1).rstrip(".").lower()
    m = re.fullmatch(r"@?([A-Za-z0-9_.]{1,30})", t)
    if m and (t.startswith("@") or "." not in t):
        return "instagram", m.group(1).rstrip(".").lower()
    if re.search(r"\s", t) or "." not in t:
        return None, None
    if not re.match(r"https?://", t):
        t = "https://" + t
    return "web", t


def known(cfg, kind, value):
    if kind == "instagram":
        return any(a["handle"].lower() == value for a in (cfg.get("instagram") or {}).get("accounts", []))
    host = urlparse(value).netloc.lower().removeprefix("www.")
    blob = json.dumps(cfg.get("jsonld_sources", [])).lower()
    return bool(host) and host in blob


def judge(http, inp, note, facts):
    out = ig.ask_model(JUDGE.format(input=inp, note=note or "(geen)", facts=facts), http, log)
    if isinstance(out, list):
        out = out[0] if out else None
    return out if isinstance(out, dict) else None


def page_facts(http, url):
    r = http.s.get(url, timeout=25)
    if r.status_code >= 400:
        raise RuntimeError(f"de site gaf foutcode {r.status_code}")
    soup = BeautifulSoup(r.text, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    desc = soup.find("meta", attrs={"name": "description"})
    for t in soup(["script", "style", "noscript", "svg"]):
        t.decompose()
    body = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))[:3500]
    handles = []
    for h in re.findall(r"instagram\.com/([A-Za-z0-9_.]{2,30})", r.text):
        h = h.rstrip(".").lower()
        if h not in SKIP and h not in handles:
            handles.append(h)
    facts = f"Website {url}\nTitel: {title}\nOmschrijving: {desc.get('content', '') if desc else ''}\nTekst: {body}"
    return facts, handles


def ig_facts(http, handle):
    token = ig.ig_token()
    if not token:
        raise LookupError("Instagram connection not set up yet")
    user = os.environ.get("IG_USER_ID") or ig.resolve_ig_user(http, token, log)
    if not user:
        raise LookupError("Instagram connection not set up yet")
    fields = (f"business_discovery.username({handle}){{username,name,biography,website,followers_count,"
              f"media.limit(6){{caption,timestamp}}}}")
    data = http.s.get(f"{ig.GRAPH}/{user}", params={"fields": fields, "access_token": token}, timeout=30).json()
    if "error" in data:
        msg = data["error"].get("message", "")
        if data["error"].get("code") in (10, 190, 200) or "permission" in msg.lower():
            raise LookupError(f"Instagram connection not working yet ({msg[:80]})")
        raise RuntimeError("account not found, or not a business/creator account")
    bd = data.get("business_discovery") or {}
    caps = [(m.get("timestamp", "")[:10], (m.get("caption") or "")[:500]) for m in (bd.get("media") or {}).get("data", [])]
    facts = (f"Instagram @{handle} ({bd.get('name')}), {bd.get('followers_count')} volgers\n"
             f"Bio: {bd.get('biography')}\nWebsite: {bd.get('website')}\nRecente posts:\n"
             + "\n".join(f"- {d}: {c}" for d, c in caps))
    return facts


def add_website(url, verdict):
    kind = "festival" if verdict.get("kind") == "festival" else "club"
    cmd = [sys.executable, "-m", "scraper.add_source", "--url", url, "--name", verdict.get("name") or urlparse(url).netloc,
           "--kind", kind, "--report", "/tmp/add_report.md"]
    if verdict.get("city"):
        cmd += ["--city", verdict["city"]]
    res = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=600)
    log(res.stdout[-1500:])
    return res.returncode


def add_ig(handle, verdict, cfg):
    if known(cfg, "instagram", handle):
        return False
    insert_ig_account(CONFIG, {"handle": handle, "name": verdict.get("name") or handle,
                               "venue": verdict.get("venue"), "city": verdict.get("city"),
                               "note": f"suggested {date.today().isoformat()}"})
    return True


LOOKUP = """Iemand stuurde deze tip in voor Dansplan, een kaart met dansfeesten in Nederland, België en het Duitse grensgebied (tot en met Keulen, Düsseldorf, het Ruhrgebied, Münster en Osnabrück):
"{input}"
Toelichting: {note}

Welke club, bar, collectief of festival wordt hiermee bedoeld (meestal in Amsterdam of elders in NL/BE)?
Geef de officiële website en het officiële Instagram-account. Verzin niets: wat je niet zeker weet, wordt null.
Antwoord alleen met JSON, zonder uitleg eromheen:
{{"name": "...", "city": "...", "website": "https://... of null", "instagram": "handle zonder @ of null"}}"""

STATE = os.path.join(ROOT, "data", "suggestion_state.json")


def _ask_lookup(http, key, models, text, note, search):
    body = {"contents": [{"role": "user", "parts": [{"text": LOOKUP.format(input=text, note=note or "(geen)")}]}],
            "generationConfig": {"temperature": 0}}
    if search:
        body["tools"] = [{"google_search": {}}]
    for model in models:
        try:
            r = http.s.post(f"{ig.GEMINI_BASE}/models/{model}:generateContent", timeout=60, json=body,
                            headers={"x-goog-api-key": key, "Content-Type": "application/json"})
        except Exception as e:  # noqa: BLE001
            log(f"  {model}: {type(e).__name__}")
            continue
        if r.status_code != 200:
            log(f"  {model} {'met zoeken ' if search else ''}gaf {r.status_code}: {r.text[:160]!r}")
            continue
        try:
            txt = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
            m = re.search(r"\{.*\}", txt, re.S)
            found = json.loads(m.group(0)) if m else None
        except Exception:  # noqa: BLE001
            found = None
        return found if isinstance(found, dict) else None
    return None


def _site_ok(http, url, name):
    """Does this address open, and does the page mention the name? Guards against invented URLs."""
    try:
        r = http.s.get(url, timeout=20)
    except Exception:  # noqa: BLE001
        return False
    if r.status_code >= 400:
        return False
    words = [w for w in re.findall(r"[a-z0-9]{3,}", (name or "").lower()) if w not in ("bar", "club", "the", "amsterdam", "cafe")]
    page = (r.url + " " + r.text[:200000]).lower()
    return not words or any(w in page for w in words)


def _ig_ok(http, handle):
    """Is this a real business/creator account? A model guessing handles gets them wrong surprisingly often."""
    handle = str(handle).strip().lstrip("@").lower()
    try:
        ig_facts(http, handle)
        return True
    except LookupError:
        return True  # no Instagram connection to check with: let the normal flow decide later
    except Exception:  # noqa: BLE001
        return False


def lookup_name(http, text, note, search=False):
    """A bare name ("bar pamela moet er ook in"): the light model names the site from what it knows, our code
    checks the site is real. With search=True (the backburner), a heavier model googles it with the paid key."""
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    models = ig._gemini_candidates(http, key, log)
    if not search:
        found = _ask_lookup(http, key, models, text, note, False)
        log(f"  uit kennis: {found}")
        if found and found.get("website"):
            kind, url = classify(str(found["website"]))
            if kind == "web" and _site_ok(http, url, found.get("name") or text):
                return found
            log("  website klopt niet of is niet te openen")
            found["website"] = None
        if found and found.get("instagram") and not _ig_ok(http, found["instagram"]):
            log(f"  Instagram @{found['instagram']} bestaat niet als zakelijk account")
            found["instagram"] = None
        return found if found and found.get("instagram") else None
    skey = os.environ.get("GEMINI_SEARCH_KEY") or key
    heavy = [m for m in models if "lite" not in m] + [m for m in models if "lite" in m]
    found = _ask_lookup(http, skey, heavy, text, note, True)
    log(f"  via zoeken: {found}")
    if found and found.get("website"):
        kind, url = classify(str(found["website"]))
        if kind != "web" or not _site_ok(http, url, found.get("name") or text):
            found["website"] = None
    if found and found.get("instagram") and not _ig_ok(http, found["instagram"]):
        found["instagram"] = None
    return found if found and (found.get("website") or found.get("instagram")) else None


def _load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)


def handle_one(http, box, item):
    row, inp, note = item["row"], str(item["input"]), str(item.get("note") or "")
    log(f"Rij {row}: {inp!r}")
    with open(CONFIG, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    kind, value = classify(inp)
    extra = []
    if not kind:
        # Gewoon een naam of een zin: eerst opzoeken wat er bedoeld wordt.
        st = _load_state()
        sid = f"{row}:{inp}"
        tries = st.get(sid, 0)
        found = lookup_name(http, inp, note, search=tries >= 1)
        if not found or not (found.get("website") or found.get("instagram")):
            if tries == 0:
                st[sid] = 1
                _save_state(st)
                return box.mark(row, "wacht", "Not found right away; a web search follows in the next round.")
            return box.mark(row, "rejected", "Couldn't find a website or Instagram for this name. Send the link or the @ account.")
        h = str(found.get("instagram") or "").strip().lstrip("@").lower() or None
        if found.get("website"):
            kind, value = classify(str(found["website"]))
            extra = [h] if h else []
        if not kind and h:
            kind, value = "instagram", h
        if not kind:
            return box.mark(row, "rejected", "Couldn't find a website or Instagram for this name.")
        note = f"{note} (found: {found.get('name')}, {found.get('city')})".strip()
    if known(cfg, kind, value):
        return box.mark(row, "already listed", "Already listed.")

    if kind == "instagram":
        try:
            facts = ig_facts(http, value)
        except LookupError as e:
            return box.mark(row, "wacht", f"{e}; will retry later.")
        except Exception as e:  # noqa: BLE001
            return box.mark(row, "rejected", str(e))
        v = judge(http, "@" + value, note, facts)
        if not v:
            return box.mark(row, "wacht", "No answer from the language model; will retry later.")
        if not v.get("relevant"):
            return box.mark(row, "rejected", v.get("reason") or "Not about dance parties.")
        add_ig(value, v, cfg)
        return box.mark(row, "added", f"Instagram @{value}: {v.get('reason', '')}")

    try:
        facts, handles = page_facts(http, value)
    except Exception as e:  # noqa: BLE001
        return box.mark(row, "rejected", f"Couldn't open the site: {e}")
    v = judge(http, value, note, facts)
    if not v:
        return box.mark(row, "wacht", "No answer from the language model; will retry later.")
    if not v.get("relevant"):
        return box.mark(row, "rejected", v.get("reason") or "Not about dance parties.")
    if add_website(value, v) == 0:
        return box.mark(row, "added", f"Website: {v.get('reason', '')}")
    with open(CONFIG, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    for h in (extra + handles)[:1]:
        if add_ig(h, v, cfg):
            return box.mark(row, "added", f"Agenda not readable, added Instagram @{h} instead.")
        return box.mark(row, "already listed", f"Instagram @{h} is already listed.")
    return box.mark(row, "interesting", "Fits Dansplan, but the agenda can't be read automatically and no Instagram was found.")


def main():
    box = Box()
    if not box.ok():
        log("Geen SUGGEST_URL/SUGGEST_KEY: brievenbus nog niet aangesloten.")
        return
    items = box.pending()
    log(f"{len(items)} inzendingen te doen")
    http = Http(delay=1)
    for item in items[:MAX_PER_RUN]:
        try:
            handle_one(http, box, item)
        except Exception as e:  # noqa: BLE001
            log(f"  fout bij rij {item.get('row')}: {e}")


if __name__ == "__main__":
    main()
