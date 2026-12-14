"""One-off: for each venue, try candidate addresses; keep the first that opens and mentions the venue,
then test its agenda (scraper.add_source). Prints SITE<TAB>name<TAB>url-or-dash<TAB>agenda result."""
import subprocess
import sys

import yaml

from .common import Http
from .suggestions import CONFIG, ROOT, _site_ok, known

C = {
    "Bar Bukowski": ["https://barbukowski.nl"],
    "Bar Dancing Multipla": ["https://multipla.amsterdam", "https://www.multipla.amsterdam"],
    "Benelux Bar": ["https://be-ne-lux.bar"],
    "Bitterzoet": ["https://www.bitterzoet.com"],
    "BR020": ["https://br020.nl", "https://www.br020.com", "https://br020.amsterdam"],
    "BRET": ["https://www.bret.bar"],
    "Café Brecht": ["https://cafebrecht.nl"],
    "Canvas": ["https://www.volkshotel.nl/agenda"],
    "Club John Doe": ["https://clubjohndoe.nl", "https://www.clubjohndoe.com", "https://johndoe.amsterdam"],
    "Club RAUM": ["https://clubraum.nl", "https://www.clubraum.com"],
    "CUE": ["https://cue.amsterdam", "https://www.cueamsterdam.com", "https://cue-amsterdam.nl"],
    "De Nada": ["https://denada.amsterdam", "https://www.denada.nl", "https://denadamusic.com"],
    "De Nieuwe Anita": ["https://www.denieuweanita.nl"],
    "Doka": ["https://www.volkshotel.nl/agenda/doka", "https://www.volkshotel.nl/en/agenda"],
    "Garage Noord": ["https://garagenoord.com", "https://www.garagenoord.nl"],
    "Lagerwal": ["https://lagerwal.nl", "https://www.lagerwal.amsterdam"],
    "Levenslang": ["https://levenslang.amsterdam", "https://www.levenslang.nl"],
    "Lofi": ["https://lofi.amsterdam"],
    "Loop51": ["https://loop51.nl", "https://www.loop51.com", "https://loop51.amsterdam"],
    "murmur": ["https://murmur.amsterdam", "https://www.murmur.ams", "https://murmurams.com"],
    "OCCII": ["https://occii.org"],
    "Oedipus": ["https://oedipus.com/craftspace", "https://oedipus.com"],
    "OT301": ["https://ot301.nl"],
    "Pllek": ["https://www.pllek.nl"],
    "Radio Radio": ["https://radioradio.radio", "https://www.radioradio.nl"],
    "Radion": ["https://radion.amsterdam"],
    "Sexyland": ["https://sexyland.world", "https://www.sexyland.amsterdam"],
    "Shelter": ["https://shelteramsterdam.nl"],
    "SISSI'S": ["https://sissis.amsterdam", "https://www.sissis.nl"],
    "Skatecafé": ["https://skatecafe.nl"],
    "Supperclub": ["https://supper.nl", "https://www.supperclub.com"],
    "Thuishaven": ["https://thuishaven.nl"],
    "Toekomstmuziek": ["https://toekomstmuziek.nl", "https://www.toekomstmuziek.amsterdam"],
    "Tolhuistuin": ["https://tolhuistuin.nl"],
    "Vondelbunker": ["https://vondelbunker.nl"],
    "Warehouse Elementenstraat": ["https://warehouseelementenstraat.nl", "https://www.elementenstraat.nl"],
    "WestWeelde": ["https://westweelde.nl", "https://www.westweelde.com"],
    "Yellow House": ["https://yellowhouse.amsterdam", "https://www.yellowhouseamsterdam.nl"],
}


def main():
    http = Http(delay=0.5)
    for name, urls in C.items():
        site = next((u for u in urls if _site_ok(http, u, name)), None)
        if not site:
            print(f"SITE\t{name}\t-\tno working address", flush=True)
            continue
        with open(CONFIG, encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        if known(cfg, "web", site):
            print(f"SITE\t{name}\t{site}\talready a source", flush=True)
            continue
        res = subprocess.run([sys.executable, "-m", "scraper.add_source", "--url", site, "--name", name,
                              "--city", "Amsterdam", "--kind", "club", "--report", "/tmp/r.md"],
                             cwd=ROOT, capture_output=True, text=True, timeout=300)
        last = " / ".join([l for l in res.stdout.splitlines() if l.strip()][-1:])[:160]
        print(f"SITE\t{name}\t{site}\t{'ADDED' if res.returncode == 0 else 'agenda not readable'}: {last}", flush=True)


if __name__ == "__main__":
    main()
