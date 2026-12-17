"""Live test: token -> linked IG account -> latest posts of a few accounts -> events. Prints, writes nothing."""
import os
import sys
from datetime import datetime

from .common import Http
from .sources import instagram as ig

HANDLES = sys.argv[1:] or ["bartheoamsterdam", "nachtwinkel020"]
VENUES = {"bartheoamsterdam": ("Bar Theo", "Amsterdam", [1, 2, 3, 4, 5, 6])}


def log(m):
    print(m, flush=True)


if __name__ == "__main__":
    http = Http(delay=0.5)
    token = ig.ig_token()
    raw = os.environ.get("IG_TOKEN", "")
    print("token aanwezig:", bool(token), "lengte", len(token), "(ruw", len(raw), ")", "begint met EAA:", token.startswith("EAA"))
    me = http.s.get(f"{ig.GRAPH}/me", params={"fields": "id,name", "access_token": token}, timeout=30).json()
    print("ME", {k: v for k, v in me.items() if k != "id"} if "error" not in me else me["error"].get("message"))
    perms = http.s.get(f"{ig.GRAPH}/me/permissions", params={"access_token": token}, timeout=30).json()
    print("PERMS", [p["permission"] for p in perms.get("data", []) if p.get("status") == "granted"])
    user = ig.resolve_ig_user(http, token, log)
    print("IG_USER", user)
    if not user:
        sys.exit(1)
    for h in HANDLES:
        print("=" * 60)
        try:
            posts = ig.fetch_posts(http, user, h, token, limit=4)
        except Exception as e:  # noqa: BLE001
            print(f"@{h}: FOUT {e}")
            continue
        print(f"@{h}: {len(posts)} posts")
        v = VENUES.get(h)
        acc = {"handle": h, "name": v[0] if v else h, "vision": os.environ.get("IG_VISION") == "1"}
        if v:
            acc.update(venue=v[0], city=v[1], open_days=v[2])
        for p in posts:
            cap = (p.get("caption") or "").replace("\n", " ")
            print(f"--- {p['timestamp']} {p.get('media_type')} {p.get('permalink')}\n    {cap[:220]}")
            parsed = ig.parse_post(acc, p, http, log) if (p.get("caption") or acc["vision"]) else []
            for e in ig.to_events(acc, p, parsed or [], {"days_ahead": 60}):
                print(f"    EVENT {e['date']} {e.get('start') or ''} | {e['title']} | {e.get('venue')} | {', '.join(e.get('artists') or [])}")
            if parsed and not ig.to_events(acc, p, parsed, {"days_ahead": 60}):
                print(f"    (model vond {len(parsed)}, maar allemaal in het verleden of buiten bereik)")
    print("klaar", datetime.now().isoformat(timespec="seconds"))
