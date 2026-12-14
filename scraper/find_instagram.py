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
AGENCIES = {
    "Triangle Agency": ["https://triangleagency.com", "https://www.triangleagency.com/contact"],
    "Octopus Agents": ["https://octopus-agents.com", "https://octopus-agents.com/contact"],
    "Pontoon Bookings": ["https://pontoonbookings.com", "https://www.pontoonbookings.com/contact"],
    "KLS Bookings": ["https://klsbookings.com", "https://www.klsbookings.com/contact"],
    "First Frequency": ["https://firstfrequency.nl", "https://www.firstfrequency.nl/contact"],
    "Strength in Sound": ["https://strengthinsound.nl", "https://www.strengthinsound.nl/contact"],
    "2Twenty Agency": ["https://2twentyagency.com", "https://www.2twentyagency.com/contact"],
    "Spektre": ["https://spektre.nl"],
    "GEM Bookings": ["https://gembookings.nl"],
    "Bureau Punt": ["https://bureaupunt.nl"],
    "Jackmode": ["https://jackmode.com"],
    "Phuture West": ["https://phuturewest.com/contact", "https://phuturewest.com/about"],
    "Liwyn": ["https://liwyn.com/contact", "https://liwyn.com/about"],
    "Peoples Agency": ["https://peoplesagency.nl"],
    "Anna Agency": ["https://www.annaagency.com", "https://anna-agency.com", "https://www.anna.agency"],
    "Delia Bookings": ["https://deliabookings.com", "https://www.delia-bookings.com", "https://delia.agency"],
    "AMS Bookings": ["https://amsbookings.com"],
    "Submit Agency": ["https://submit-agency.nl"],
    "Razzmatazz": ["https://razzmatazz.nl", "https://www.razzmatazzagency.com", "https://razzmatazz.agency"],
    "Making Patterns": ["https://makingpatterns.com", "https://making-patterns.com"],
    "Spray / Proxy": ["https://proxyagency.co"],
    "Temporary Secretary": ["https://temporary-secretary.net/contact"],
    "Analog Agency": ["https://analog-a.com/contact"],
    "Orchid AM": ["https://orchid-am.com/contact"],
    "Rhythmic Culture": ["https://rhythmicculture.com"],
    "Nightshift Agency": ["https://nightshift-agency.com"],
    "Apelago": ["https://apelago.com"],
}
SKIP = {"p", "reel", "reels", "explore", "stories", "accounts", "about", "developer", "legal", "sharer", "tv"}

if __name__ == "__main__":
    http = Http(delay=0.5)
    todo = AGENCIES if sys.argv[1:] == ["agencies"] else SITES
    for name, urls in todo.items():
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
