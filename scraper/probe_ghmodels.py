"""Probe GitHub Models from Actions: catalog + one tiny chat call. Prints status/content-type/body head."""
import os
import requests

tok = os.environ.get("GITHUB_TOKEN", "")
H = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json",
     "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"}
r = requests.get("https://models.github.ai/catalog/models", headers=H, timeout=30)
print("GHM catalog", r.status_code, r.headers.get("content-type"), len(r.content))
try:
    ids = [m.get("id") for m in r.json()]
    print("GHM ids", [i for i in ids if any(k in i for k in ("gpt-4o", "gpt-4.1", "mini"))][:15])
except Exception as e:  # noqa: BLE001
    print("GHM catalog body", r.text[:300].replace("\n", " "), e)
for model in ("openai/gpt-4o-mini", "openai/gpt-4.1-mini"):
    r = requests.post("https://models.github.ai/inference/chat/completions", headers=H, timeout=60, json={
        "model": model, "messages": [{"role": "user", "content": 'Answer with JSON {"ok": true}'}]})
    print("GHM chat", model, r.status_code, r.headers.get("content-type"), r.text[:300].replace("\n", " "))
