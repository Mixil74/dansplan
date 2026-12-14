"""Probe: one Gemini call with and one without Google Search, print the full answer or error."""
import json
import os

import requests

key = os.environ["GEMINI_API_KEY"].strip()
base = "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent"
for label, extra in (("plain", {}), ("search", {"tools": [{"google_search": {}}]})):
    r = requests.post(base, headers={"x-goog-api-key": key, "Content-Type": "application/json"}, timeout=60,
                      json={"contents": [{"role": "user", "parts": [{"text": "Website of Bar Bukowski Amsterdam? One line."}]}], **extra})
    print("PROBE", label, r.status_code, json.dumps(r.json(), ensure_ascii=False)[:1500])
