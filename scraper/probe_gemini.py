"""Probe: one Gemini call with and one without Google Search, print the full answer or error."""
import json
import os

import requests

key = os.environ["GEMINI_API_KEY"].strip()
skey = (os.environ.get("GEMINI_SEARCH_KEY") or key).strip()
print("PROBE search key aanwezig:", bool(os.environ.get("GEMINI_SEARCH_KEY")))
base = "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent"
for label, extra in (("plain", {}), ("search", {"tools": [{"google_search": {}}]})):
    r = requests.post(base, headers={"x-goog-api-key": skey if label == "search" else key, "Content-Type": "application/json"}, timeout=60,
                      json={"contents": [{"role": "user", "parts": [{"text": "Official website and Instagram of the Amsterdam bar Bar Pamela? One line."}]}], **extra})
    print("PROBE", label, r.status_code, json.dumps(r.json(), ensure_ascii=False)[:1500])
