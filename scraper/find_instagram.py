"""Find Instagram handles by reading each website and collecting instagram.com links."""
import re
import sys
from collections import Counter
from urllib.parse import urljoin

from .common import Http

SITES = {
    "Bar Bukowski": ["https://barbukowski.nl"],
    "Bar Dancing Multipla": ["https://multipla.amsterdam"],
    "Bitterzoet": ["https://www.bitterzoet.com"],
    "BR020": ["https://www.br020.nl", "https://br020.com"],
    "Café Brecht": ["https://cafebrecht.nl"],
    "Canvas": ["http://www.canvasopde7e.nl/", "https://www.volkshotel.nl"],
    "Club John Doe": ["http://www.clubjohndoe.nl/"],
    "De Nieuwe Anita": ["https://denieuweanita.nl"],
    "EAST Techno Collective": ["https://www.eastamsterdam.com"],
    "Fornax Collective": ["https://fornaxcollective.com"],
    "Kromanti": ["https://kromanti.com"],
    "Lagerwal": ["https://lagerwal.nl"],
    "Levenslang": ["https://www.levenslang.amsterdam/"],
    "OCCII": ["https://occii.org"],
    "Oedipus Craft Space": ["http://www.oedipus.com"],
    "OT301": ["http://ot301.nl/"],
    "Pllek": ["http://www.pllek.nl/"],
    "Sexyland": ["https://sexyland.world"],
    "SISSI'S": ["https://www.sissisamsterdam.nl/"],
    "Subbacultcha": ["https://subbacultcha.nl"],
    "Toekomstmuziek": ["https://www.toekomstmuziek.com/"],
    "Tolhuistuin": ["https://tolhuistuin.nl"],
    "Vondelbunker": ["https://vondelbunker.nl"],
    "Warehouse Elementenstraat": ["https://elementenstraat.nl/"],
    "WestWeelde": ["http://www.westweelde.nl/"],
}
SKIP = {"p", "reel", "reels", "explore", "stories", "accounts", "about", "developer", "legal", "sharer", "tv"}

if __name__ == "__main__":
    http = Http(delay=0.5)
    for name, urls in SITES.items():
        found = Counter()
        status = []
        for url in urls:
            try:
                r = http.s.get(url, timeout=20)
                status.append(f"{r.status_code}")
                for h in re.findall(r"instagram\.com/([A-Za-z0-9_.]{2,30})", r.text):
                    h = h.rstrip(".")
                    if h.lower() not in SKIP:
                        found[h.lower()] += 1
            except Exception as e:  # noqa: BLE001
                status.append(type(e).__name__)
            if found:
                break
        print(f"IG\t{name}\t{','.join(h for h, _ in found.most_common(3)) or '-'}\t{' '.join(status)}")
