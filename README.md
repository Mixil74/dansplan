# Dansplan

Kies een datum en een plek, en zie welke clubnachten en dancefestivals er binnen
een straal te doen zijn. De agenda wordt twee keer per dag automatisch opgehaald
van Resident Advisor, Partyflock, Follow the Beat, Techno Airlines, DJGuide en
losse clubsites, ontdubbeld en op de kaart gezet.

Een zoekopdracht staat in de URL (`#d=2026-12-05&p=Utrecht&r=40`), dus je kunt
een link naar "zaterdag rond Utrecht" zo doorsturen naar vrienden.

## Zo werkt het

```
scraper/
  sources/ra.py       Resident Advisor via de GraphQL-interface van ra.co
  sources/jsonld.py   alle sites met schema.org-Event-data (JSON-LD)
  geo.py              locaties: brondata, cache, OpenStreetMap Nominatim, stadscentrum
  dedupe.py           hetzelfde feest van verschillende sites samenvoegen
  run.py              alles draaien, schrijft site/events.json en site/status.json
config.yaml           bronnen, gebieden, hoe ver vooruit
data/venues.json      cache van zaal-coördinaten (groeit vanzelf)
data/venues_manual.json  handmatige correcties
site/                 de website (statisch: HTML, CSS, JS, Leaflet)
```

`site/status.html` laat per bron zien hoeveel events er binnenkwamen en wat er
misging. Daar kijk je als eerste als een bron 0 oplevert.

## Online zetten (GitHub, gratis)

1. Maak een account op github.com als je dat nog niet hebt.
2. Maak een nieuwe **openbare** repository, bijvoorbeeld `partyplanner`.
   GitHub Pages en onbeperkt Actions zijn alleen gratis bij openbare repo's.
   De site krijgt `noindex`, dus zoekmachines laten hem met rust, maar wie de
   link heeft, kan hem openen.
3. Upload de inhoud van deze map (of `git push`).
4. In de repo: **Settings → Pages → Source: GitHub Actions**.
5. **Actions → Agenda bijwerken → Run workflow** voor de eerste run.
   Daarna draait hij elke dag om ±05:20 en ±15:20.
6. De site staat op `https://mixil74.github.io/partyplanner/`.
7. Vul in `config.yaml` bij `nominatim_user_agent` je GitHub-naam in.

## Lokaal draaien

```
pip install -r requirements.txt
python -m scraper.run              # alles
python -m scraper.run --only ra    # alleen Resident Advisor
python -m pytest tests -q          # tests op nepdata
cd site && python -m http.server   # site bekijken op localhost:8000
```

## Bron toevoegen

Makkelijkst: op de site via **Bronnen → Site toevoegen**. Dat maakt een issue
aan; een workflow test de site en zet hem in `config.yaml` als er bruikbare
eventgegevens op staan. Alleen issues van de eigenaar van de repo worden
verwerkt. Met de hand kan ook:

Heeft een club een agendapagina met JSON-LD (bekijk de paginabron en zoek op
`application/ld+json`), dan is het een paar regels in `config.yaml`:

```yaml
  - name: Garage Noord
    kind: club
    venue: Garage Noord
    city: Amsterdam
    listing_urls: [https://garagenoord.com/agenda]
```

Geen JSON-LD? Dan is een eigen parser nodig in `scraper/sources/`.

## Eigen domein

GitHub Pages ondersteunt een eigen domein gratis (Settings → Pages → Custom
domain), maar de domeinnaam zelf kost geld: een .nl is ongeveer € 5 tot € 10 per jaar.
Echt gratis domeinnamen bestaan nauwelijks nog; `mixil74.github.io` is de
gratis variant.

## Kanttekeningen

- Resident Advisor en de meeste andere bronnen hebben geen officiële API. Dit
  is bedoeld voor persoonlijk gebruik op klein volume. Voor een openbare site
  zou je toestemming moeten vragen of officiële feeds gebruiken.
- Sites veranderen. Reken erop dat een scraper af en toe stukgaat; de
  statuspagina laat zien welke.
