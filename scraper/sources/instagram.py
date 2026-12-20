"""Instagram posts of clubs, DJ bars and collectives -> events.

Posts come from the Instagram Graph API (Business Discovery), which reads
public business/creator accounts through our own linked account. The
captions are turned into events by a language model (Gemini's free tier,
key in the GEMINI_API_KEY secret).

Each post is parsed once; results are cached in data/ig_cache.json.
Without IG_TOKEN this source does nothing.
"""
import json
import os
import re
import time
from datetime import datetime, timedelta

from ..common import make_event, parse_dt

GRAPH = "https://graph.facebook.com/v25.0"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CACHE_PATH = os.path.join(ROOT, "data", "ig_cache.json")
DAYS = ["maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag"]

PROMPT = """Je leest Instagram-posts van clubs, DJ-cafés en feestcollectieven in Nederland en haalt er de feesten uit.

Account: @{handle} ({name}){venue_line}
Geplaatst op: {posted} ({posted_day})

Onderschrift:
\"\"\"
{caption}
\"\"\"

Regels:
- Geef alleen feesten/avonden met muziek die nog moeten komen of op de plaatsingsdag zijn. Geen terugblikken ("thanks for last night", foto's achteraf), geen merch, geen vacatures.
- Datum: gebruik een expliciete datum als die er staat. Staan er alleen dagnamen:
  * Een weekoverzicht ("this week", "another week", een rijtje dagen): alle dagen vallen in de week (maandag t/m zondag) waarin gepost is, ook als die dag al voorbij is.
  * Een losse aankondiging ("this friday", "tonight", "tomorrow"): de eerstvolgende zo'n dag vanaf de plaatsingsdatum.
- Kun je de datum niet met zekerheid bepalen, zet dan "date_uncertain": true.
- Een avond die na middernacht doorloopt, hoort bij de datum waarop hij begint.
- Zaal: als het onderschrift een andere plek noemt dan het account, gebruik die plek. Anders leeg laten.
- title: de naam van de avond (bijv. "Bigger Fish To 2 Fry"), of de artiesten als er geen naam is. Kort.
- Kondigt de post één artiest aan voor een feest (line-up per artiest gepost, "Caim at Colorfloor", "next up: Bambi"), dan is title de naam van het feest en staat de artiest alleen in artists. Is de naam van het feest onbekend, gebruik dan de naam van het account of de serie, niet de artiest.
- artists: DJ's/artiesten als losse namen, zonder @ (gebruik de naam, niet de handle, als beide er staan).
- kind: "club" voor clubnachten en bar-avonden, "festival" voor festivals.
- bar_night: true voor een gewone baravond zonder line-up ("Barnight", "open bar with DJ").

Antwoord ALLEEN met JSON in deze vorm, zonder uitleg:
{{"events": [{{"date": "YYYY-MM-DD", "start": "HH:MM" of null, "end": "HH:MM" of null, "title": "...", "venue": "..." of null, "city": "..." of null, "artists": ["..."], "kind": "club", "bar_night": false, "date_uncertain": false}}]}}
Geen feesten? Antwoord {{"events": []}}."""


def ig_token():
    """The Meta token from the secret, without stray spaces, line breaks or quotes from copy-pasting."""
    return re.sub(r"[\s\"']", "", os.environ.get("IG_TOKEN", ""))


def _load_cache():
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(cache):
    cutoff = time.time() - 60 * 86400
    cache = {k: v for k, v in cache.items() if v.get("t", 0) > cutoff}
    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, separators=(",", ":"))


GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
_gemini_model = None


def _gemini_candidates(http, key, log):
    """Flash models the key can use, newest first. Google renames them often, so ask instead of hardcoding."""
    global _gemini_model
    if isinstance(_gemini_model, list):
        return _gemini_model
    forced = os.environ.get("GEMINI_MODEL")
    if forced:
        _gemini_model = [forced]
        return _gemini_model
    r = http.s.get(f"{GEMINI_BASE}/models", headers={"x-goog-api-key": key}, params={"pageSize": 1000}, timeout=30)
    if r.status_code >= 400:
        log(f"instagram: modellenlijst gaf {r.status_code}: {r.text[:300]!r}")
    ids = [m.get("name", "").split("/")[-1] for m in r.json().get("models", [])
           if "generateContent" in m.get("supportedGenerationMethods", [])]
    bad = ("image", "tts", "live", "audio", "embedding", "preview", "exp", "thinking", "native")
    flash = [i for i in ids if "flash" in i and not any(b in i for b in bad)]

    def version(i):
        m = re.search(r"(\d+(?:\.\d+)?)", i)
        return (float(m.group(1)) if m else 0, "lite" not in i)
    flash.sort(key=version, reverse=True)
    # The newest lite model first: fast, plenty for reading captions, and rarely overloaded.
    lite = [i for i in flash if "lite" in i][:1]
    _gemini_model = (lite + [i for i in flash if i not in lite] or ["gemini-flash-latest"])[:5]
    log(f"instagram: taalmodellen {', '.join(_gemini_model)} (uit {len(ids)})")
    return _gemini_model


def ask_model(prompt, http, log, images=None):
    """Send one prompt to Gemini (native endpoint; new AQ. keys don't work on the OpenAI one); return JSON or None.
    The free key goes first, every time, with patience: a few rounds of waiting before the paid key is used.
    The paid key is a safety net with a cap per run (GEMINI_PAID_MAX, default 100 calls), so a bad day
    on the free tier can't drain the balance. Anything left unread is simply read in the next run."""
    global _FREE_FAILS, _FREE_SKIP, PAID_CALLS, FREE_OK, FREE_BAD
    free, paid = os.environ.get("GEMINI_API_KEY"), os.environ.get("GEMINI_SEARCH_KEY")
    if not free and not paid:
        log("instagram: geen GEMINI_API_KEY voor het taalmodel")
        return None
    if free and _FREE_SKIP <= 0:
        for wait in (0, 30, 90):           # the free tier is often only briefly overloaded
            if wait:
                log(f"instagram: gratis key bezet, {wait}s wachten")
                time.sleep(wait)
            out = _ask_with_key(prompt, http, log, free, images=images)
            if out is not None:
                _FREE_FAILS = 0
                FREE_OK += 1
                return out
            FREE_BAD += 1
        _FREE_FAILS += 1
        if _FREE_FAILS >= 3:                # down for a while: give it a rest for the next 10 prompts
            _FREE_SKIP, _FREE_FAILS = 10, 0
            log("instagram: gratis key lijkt even plat, 10 prompts overslaan")
    elif _FREE_SKIP > 0:
        _FREE_SKIP -= 1
    if paid and PAID_CALLS < int(os.environ.get("GEMINI_PAID_MAX", 100)):
        PAID_CALLS += 1
        if PAID_CALLS == 1:
            log("instagram: door met de betaalde key")
        return _ask_with_key(prompt, http, log, paid, paid=True, images=images)
    if paid:
        log("instagram: plafond betaalde key bereikt; de rest volgt bij de volgende run")
    return None


_FREE_FAILS = _FREE_SKIP = PAID_CALLS = FREE_OK = FREE_BAD = 0


def _ask_with_key(prompt, http, log, key, paid=False, images=None):
    models = _gemini_candidates(http, key, log)
    if paid:   # paid key: the cheap lite model is plenty, and it isn't overloaded like the free tier
        models = [m for m in models if "lite" in m][:2] or models[:2]
    for model in list(models):
        for attempt in range(2):
            try:
                parts = [{"text": prompt}] + [{"inline_data": {"mime_type": "image/jpeg", "data": b}} for b in images or []]
                r = http.s.post(f"{GEMINI_BASE}/models/{model}:generateContent", timeout=60 if images else 30,
                                headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                                json={"contents": [{"role": "user", "parts": parts}],
                                      "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}})
            except Exception as e:  # noqa: BLE001
                log(f"instagram: {model} reageert niet ({type(e).__name__}), volgende model")
                break
            if r.status_code == 429:
                if attempt == 1:
                    break
                log(f"instagram: {model} limiet, 20s wachten")
                time.sleep(20)
                continue
            if r.status_code in (500, 503, 404):
                log(f"instagram: {model} gaf {r.status_code}, volgende model")
                break
            if r.status_code >= 400:
                log(f"instagram: {model} gaf {r.status_code}: {r.text[:300]!r}")
                return None
            try:
                text = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
                text = re.sub(r"^```(json)?|```$", "", text.strip()).strip()
                out = json.loads(text)
            except Exception as e:  # noqa: BLE001
                log(f"instagram: {model} gaf onleesbaar antwoord ({e})")
                break
            if models[0] != model:
                models.remove(model)
                models.insert(0, model)
            return out
    return None


def post_images(post, http, log, limit=10):
    """The post's pictures as base64 JPEG, for accounts that put their agenda in images."""
    import base64
    urls = []
    if post.get("media_type") == "CAROUSEL_ALBUM":
        urls = [c.get("media_url") for c in (post.get("children") or {}).get("data", []) if c.get("media_type") == "IMAGE"]
    elif post.get("media_type") == "IMAGE":
        urls = [post.get("media_url")]
    out = []
    for u in [u for u in urls if u][:limit]:
        try:
            r = http.s.get(u, timeout=30)
            if r.status_code == 200 and len(r.content) < 6_000_000:
                out.append(base64.b64encode(r.content).decode())
        except Exception as e:  # noqa: BLE001
            log(f"instagram: afbeelding niet op te halen ({type(e).__name__})")
    return out


def parse_post(acc, post, http, log):
    """One post -> list of raw event dicts from the model (not yet make_event)."""
    posted = parse_dt(post["timestamp"]) or datetime.now()
    venue_line = f"\nVaste zaal van dit account: {acc['venue']}, {acc.get('city', '')}" if acc.get("venue") else ""
    prompt = PROMPT.format(handle=acc["handle"], name=acc.get("name", acc["handle"]), venue_line=venue_line,
                           posted=posted.strftime("%Y-%m-%d %H:%M"), posted_day=DAYS[posted.weekday()],
                           caption=(post.get("caption") or "")[:3000])
    images = post_images(post, http, log) if acc.get("vision") else None
    if images:
        prompt += ("\n\nDe feesten staan vooral in de bijgevoegde afbeeldingen (agenda's, timetables, flyers). "
                   "Lees de tekst in elke afbeelding: elke regel met een datum, plaats en naam is een feest. "
                   "Neem de zaal en de stad over zoals ze in de afbeelding staan.")
    res = ask_model(prompt, http, log, images=images)
    if res is None:
        return None
    if isinstance(res, list):   # model sometimes answers with the bare list, or [{"events": [...]}]
        if len(res) == 1 and isinstance(res[0], dict) and "events" in res[0]:
            res = res[0]
        else:
            res = {"events": res}
    evs = res.get("events", []) if isinstance(res, dict) else []
    return [e for e in evs if isinstance(e, dict)]


def to_events(acc, post, parsed, cfg):
    out = []
    today = datetime.now().date().isoformat()
    horizon = (datetime.now() + timedelta(days=cfg.get("days_ahead", 60))).date().isoformat()
    open_days = acc.get("open_days")  # e.g. [1,2,3,4,5,6] = di..zo (0 = maandag)
    for e in parsed or []:
        d = parse_dt(e.get("date"))
        if not d or not (today <= d.date().isoformat() <= horizon):
            continue
        if e.get("bar_night") and not acc.get("include_bar_nights", True):
            continue
        uncertain = bool(e.get("date_uncertain"))
        if open_days is not None and d.weekday() not in open_days:
            uncertain = True  # a party on a day the place is closed: probably a wrong date
        start = parse_dt(f"{e['date']} {e['start']}") if e.get("start") else d
        end = None
        if e.get("end"):
            end = parse_dt(f"{e['date']} {e['end']}")
            if end and start and end <= start:
                end += timedelta(days=1)
        ev = make_event(
            title=e.get("title") or ", ".join(e.get("artists") or [])[:80] or acc.get("name"),
            start=start, end=end, has_time=bool(e.get("start")),
            venue=e.get("venue") or acc.get("venue"), city=e.get("city") or acc.get("city"),
            kind=e.get("kind") or "club", artists=e.get("artists") or [],
            venue_url=f"https://www.instagram.com/{acc['handle']}/",
            source="@" + acc["handle"], url=post.get("permalink") or f"https://www.instagram.com/{acc['handle']}/",
        )
        if uncertain:
            ev["date_uncertain"] = True
        if e.get("bar_night"):
            ev["bar_night"] = True
        out.append(ev)
    return out


def fetch_posts(http, ig_user_id, handle, token, limit=8):
    fields = f"business_discovery.username({handle}){{username,media.limit({limit}){{id,caption,timestamp,permalink,media_type,media_url,children{{media_url,media_type}}}}}}"
    r = http.s.get(f"{GRAPH}/{ig_user_id}", params={"fields": fields, "access_token": token}, timeout=30)
    data = r.json()
    if "error" in data:
        raise RuntimeError(data["error"].get("message", str(data["error"]))[:200])
    return ((data.get("business_discovery") or {}).get("media") or {}).get("data", [])


def resolve_ig_user(http, token, log):
    r = http.s.get(f"{GRAPH}/me/accounts", params={"fields": "name,instagram_business_account", "access_token": token}, timeout=30)
    for page in r.json().get("data", []):
        ig = page.get("instagram_business_account")
        if ig:
            log(f"instagram: gekoppeld via pagina {page.get('name')}")
            return ig["id"]
    log(f"instagram: geen gekoppeld Instagram-account gevonden ({str(r.json())[:200]})")
    return None


MENTION_RE = re.compile(r"(?<![\w.])@([A-Za-z0-9_](?:[A-Za-z0-9_.]{0,28}[A-Za-z0-9_])?)")


def record_mentions(store, acc_handle, posts):
    """Who do our sources tag? Handles tagged by several of them are the best leads for new sources."""
    today = datetime.now().date().isoformat()
    for post in posts:
        for h in set(m.lower() for m in MENTION_RE.findall(post.get("caption") or "")):
            if h == acc_handle.lower():
                continue
            e = store.setdefault(h, {"by": [], "last": today})
            if acc_handle not in e["by"]:
                e["by"].append(acc_handle)
            e["last"] = today


def scrape(http, cfg, log):
    token = ig_token()
    accounts = [a for a in (cfg.get("instagram") or {}).get("accounts", []) if a.get("enabled", True)]
    if not token or not accounts:
        log("instagram: overgeslagen (geen IG_TOKEN of geen accounts)")
        return []
    ig_user = os.environ.get("IG_USER_ID") or resolve_ig_user(http, token, log)
    if not ig_user:
        return []
    cache = _load_cache()
    mpath = os.path.join(os.path.dirname(CACHE_PATH), "ig_mentions.json")
    try:
        with open(mpath, encoding="utf-8") as f:
            mentions = json.load(f)
    except (OSError, ValueError):
        mentions = {}
    events, new_posts = [], 0
    max_new = (cfg.get("instagram") or {}).get("max_new_posts", 60)
    limited = False
    for acc in accounts:
        # Remember each account's latest posts: when Meta refuses (rate limit, hiccup), the parties
        # we already know about stay on the map instead of disappearing for a run.
        ck = f"acct:{acc['handle'].lower()}"
        posts = None
        if not limited:
            try:
                posts = fetch_posts(http, ig_user, acc["handle"], token)
                cache[ck] = {"t": time.time(), "posts": [{k: p.get(k) for k in ("id", "caption", "timestamp", "permalink", "media_type")} for p in posts]}
            except Exception as e:  # noqa: BLE001
                log(f"instagram: @{acc['handle']}: {e}")
                if "request limit" in str(e).lower() or "(#4)" in str(e) or "(#32)" in str(e):
                    limited = True
                    log("instagram: Meta-limiet bereikt; de rest uit de cache van de vorige run")
        if posts is None:
            old = cache.get(ck)
            if not old or time.time() - old.get("t", 0) > 7 * 86400:
                continue
            posts = old["posts"]
            stale = True
        else:
            stale = False
        try:
            record_mentions(mentions, acc["handle"], posts)
        except Exception as e:  # noqa: BLE001
            log(f"instagram: @{acc['handle']}: mentions: {e}")
        n = 0
        for post in posts:
          try:
            pid = post["id"]
            if pid in cache:
                parsed = cache[pid]["e"]
            elif not stale and new_posts < max_new and (post.get("caption") or acc.get("vision")):
                parsed = parse_post(acc, post, http, log)
                if parsed is None:
                    continue  # model failed: try again next run
                cache[pid] = {"t": time.time(), "e": parsed}
                new_posts += 1
            else:
                continue
            got = to_events(acc, post, [e for e in parsed if isinstance(e, dict)] if isinstance(parsed, list) else [], cfg)
            events.extend(got)
            n += len(got)
          except Exception as e:  # noqa: BLE001
            log(f"instagram: @{acc['handle']}: post {post.get('id')}: {e}")
        log(f"instagram: @{acc['handle']}: {len(posts)} posts, {n} feesten")
    _save_cache(cache)
    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(mentions, f, ensure_ascii=False, indent=0, sort_keys=True)
    log(f"instagram: {new_posts} nieuwe posts door het taalmodel; {len(mentions)} getagde accounts bijgehouden")
    return events
