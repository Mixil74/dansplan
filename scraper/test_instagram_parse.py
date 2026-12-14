"""Run the caption parser on sample posts (no Instagram API needed). Uses GitHub Models."""
import json

from .common import Http
from .sources.instagram import parse_post, to_events

SAMPLES = [
    ({"handle": "bartheoamsterdam", "name": "Bar Theo", "venue": "Bar Theo", "city": "Amsterdam", "open_days": [1, 2, 3, 4, 5, 6]},
     {"id": "t1", "timestamp": "2026-12-09T14:00:00+0000", "permalink": "https://www.instagram.com/bartheoamsterdam/",
      "caption": "Another week at Bar Theo.\n\nBarnights on Tuesday and Wednesday, Isa on Thursday, Klankers & Edenfranz on Friday, "
                 "and Bigger Fish To 2 Fry with Maritte4Eva & Amandla on Saturday.\n\nClosing out the week on Sunday with Moving Closer, "
                 "bringing together DJ-Zo, Cashal Observer, BCL-2 and Roemer.\n\nSee you at the bar."}),
    ({"handle": "nachtwinkel020", "name": "Nachtwinkel", "city": "Amsterdam"},
     {"id": "t2", "timestamp": "2026-12-14T13:30:00+0000", "permalink": "https://www.instagram.com/nachtwinkel020/",
      "caption": "@nachtwinkel020 x @skatecafeamsterdam this friday w/\n\nskatecafe by @nachtwinkel020\n@amaliah.ldn b2b @reni_ldn\n@torvs\n@stynstyn\n"
                 "soundstages by orion visitors\n\ndick & dick by @bordelloaparigi\n@richelle_soigni\n@vesuviovortex\n\n1900 by @bubblingforever\n"
                 "@deschuurman.mp3\n@djrtje.wav\n@djjustme\n@djshaund\n\ntickets in bio\n\nartwork by @samvhsr"}),
]

if __name__ == "__main__":
    http = Http(delay=0)
    for acc, post in SAMPLES:
        print("=" * 70, "\n@" + acc["handle"], "geplaatst", post["timestamp"])
        parsed = parse_post(acc, post, http, print)
        print("MODEL:", json.dumps(parsed, ensure_ascii=False, indent=1))
        # Pretend 'today' is the posting day so past days of the week still show.
        for e in to_events(acc, post, parsed, {"days_ahead": 400}):
            print("  EVENT", e["date"], e["start"], "|", e["title"], "|", e["venue"], "|", ", ".join(e["artists"]),
                  "| onzeker" if e.get("date_uncertain") else "", "| barnight" if e.get("bar_night") else "")
