"""Test the mailbox: send one submission like the site does, then list as the agent does."""
import json
import os

import requests

from .suggestions import Box

box = Box()
print("adres:", box.url[:60] + "…", "sleutel aanwezig:", bool(box.key))
r = requests.post(box.url, data=json.dumps({"input": "@bartheoamsterdam", "note": "test van Claude (mag weg)",
                                             "page": "test"}), headers={"Content-Type": "text/plain"}, timeout=30)
print("insturen:", r.status_code, repr(r.text[:100]))
if box.key:
    print("lijst:", json.dumps(box.pending(), ensure_ascii=False)[:600])
else:
    print("geen SUGGEST_KEY secret: lijst overgeslagen")
