"""One-off: let the agent look up the website of each venue on the sheet and add the ones whose agenda it can read.
Only websites: Instagram accounts stay for Michiel to tick himself. Prints CHECK<TAB>name<TAB>site<TAB>result."""
import subprocess
import sys

import yaml

from .common import Http
from .suggestions import CONFIG, ROOT, classify, known, lookup_name

VENUES = ["Bar Bukowski", "Bar Dancing Multipla", "Bar Theo", "Benelux Bar", "Bitterzoet", "BR020", "BRET", "Café Brecht",
          "Canvas (Volkshotel)", "Club John Doe", "Club RAUM", "CUE", "De Nada", "De Nieuwe Anita", "Doka", "Garage Noord",
          "Lagerwal", "Levenslang", "Lofi", "Loop51", "murmur", "OCCII", "Oedipus Craft Space", "OT301", "Pllek",
          "Radio Radio", "Radion", "Sexyland", "Shelter", "SISSI'S", "Skatecafé", "Supperclub", "Thuishaven",
          "Toekomstmuziek", "Tolhuistuin", "Vondelbunker", "Warehouse Elementenstraat", "WestWeelde", "Yellow House"]


def main():
    http = Http(delay=1)
    for name in VENUES:
        q = f"{name}, Amsterdam (club, bar or venue with DJ nights)"
        found = lookup_name(http, q, "")
        if not (found or {}).get("website"):
            found = lookup_name(http, q, "", search=True)  # backburner: google it with the paid key
        site = (found or {}).get("website")
        kind, url = classify(str(site)) if site else (None, None)
        if kind != "web":
            print(f"CHECK\t{name}\t-\tno website found", flush=True)
            continue
        with open(CONFIG, encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        if known(cfg, "web", url):
            print(f"CHECK\t{name}\t{url}\talready listed", flush=True)
            continue
        res = subprocess.run([sys.executable, "-m", "scraper.add_source", "--url", url, "--name", name.split(" (")[0],
                              "--city", "Amsterdam", "--kind", "club", "--report", "/tmp/r.md"],
                             cwd=ROOT, capture_output=True, text=True, timeout=600)
        last = [l for l in res.stdout.splitlines() if l.strip()][-2:] if res.stdout.strip() else [res.stderr[-200:]]
        verdict = "ADDED" if res.returncode == 0 else "not readable"
        print(f"CHECK\t{name}\t{url}\t{verdict}: {' / '.join(last)[:200]}", flush=True)


if __name__ == "__main__":
    main()
