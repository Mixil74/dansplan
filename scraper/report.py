"""Daily numbers for the morning mail: written to site/stats.json after every scrape.

The Apps Script mailbox (tools/brievenbus.gs, function dailyMail) fetches that file once a day and
mails the "text" field. History of the last 30 runs lives in data/stats_history.json, so the mail can
say what changed since yesterday.
"""
import json
import os
import re
import time
from collections import Counter
from datetime import date, datetime, timedelta

HIST = "data/stats_history.json"
PROBLEM = re.compile(r"crashte|crash|Traceback|Invalid user id|gaf 4\d\d|403|onleesbaar|mislukt|failed", re.I)


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def build(events, status, out_dir):
    today = date.today()
    d = lambda e: (e.get("date") or "")[:10]  # noqa: E731
    tonight = sum(1 for e in events if d(e) == today.isoformat())
    week = sum(1 for e in events if today.isoformat() <= d(e) <= (today + timedelta(days=6)).isoformat())
    ams = sum(1 for e in events if (e.get("city") or "").lower() == "amsterdam"
              and today.isoformat() <= d(e) <= (today + timedelta(days=6)).isoformat())

    listed = status.get("listed_per_source", {})
    srcs = status.get("sources", [])
    ig = [s for s in srcs if s.get("instagram")]
    ig_live = [s for s in ig if s.get("listed")]
    web = [s for s in srcs if not s.get("instagram")]
    web_live = [s for s in web if s.get("listed")]
    ig_events = sum(v for k, v in listed.items() if k.startswith("@"))
    top_ig = sorted(((v, k) for k, v in listed.items() if k.startswith("@")), reverse=True)[:5]

    log = status.get("log", [])
    problems = [l for l in log if PROBLEM.search(l)]
    new_posts = next((int(m.group(1)) for l in log for m in [re.search(r"instagram: (\d+) nieuwe posts", l)] if m), 0)
    paid = next((int(m.group(1)) for l in log for m in [re.search(r"gemini: (\d+) prompts op de betaalde key", l)] if m), 0)

    disc = _load("data/discover_state.json", {})
    week_ago = time.time() - 7 * 86400
    disc_week = Counter(v.get("v") for v in disc.values() if isinstance(v, dict) and v.get("t", 0) > week_ago)

    hist = _load(HIST, [])
    prev = next((h for h in reversed(hist) if h.get("day") != today.isoformat()), None)
    fm = next((m for l in log for m in [re.search(r"gratis key (\d+) goed, (\d+) mislukt", l)] if m), None)
    free_ok, free_bad = (int(fm.group(1)), int(fm.group(2))) if fm else (0, 0)
    now = {"day": today.isoformat(), "generated": status.get("generated"), "free_ok": free_ok, "free_bad": free_bad, "total": len(events), "week": week,
           "ig_events": ig_events, "sources": len(srcs), "sources_live": len(ig_live) + len(web_live),
           "live": sorted(s["name"] for s in srcs if s.get("listed"))}

    def delta(k):
        if not prev or k not in prev:
            return ""
        n = now[k] - prev[k]
        return f" ({'+' if n >= 0 else ''}{n})"

    went_quiet = sorted(set(prev.get("live", [])) - set(now["live"])) if prev else []

    lines = [
        f"Dansplan, {today.strftime('%d-%m-%Y')} (scrape van {status.get('generated', '?')}, {status.get('seconds', '?')} s)",
        "",
        f"Feesten op de kaart: {len(events)}{delta('total')}",
        f"  vanavond: {tonight}",
        f"  komende 7 dagen: {week}{delta('week')}, waarvan Amsterdam {ams}",
        "",
        f"Bronnen: {len(srcs)}{delta('sources')}, met minstens één feest: {now['sources_live']}{delta('sources_live')}",
        f"  websites: {len(web_live)} van {len(web)} leveren iets",
        f"  Instagram: {len(ig_live)} van {len(ig)} leveren iets, samen {ig_events} feesten{delta('ig_events')}",
        f"  Instagram-posts door het taalmodel: {new_posts}" + (f" ({paid} op de betaalde key)" if paid else " (alles op de gratis key)"),
    ]
    if free_ok + free_bad:
        lines.append(f"  gratis Gemini-key: {free_ok} goed, {free_bad} mislukt ({round(100 * free_bad / (free_ok + free_bad))}% mislukt)")
    if top_ig:
        lines.append("  beste Instagram-bronnen: " + ", ".join(f"{k} {v}" for v, k in top_ig))
    if disc_week:
        lines += ["", f"Discovery-agent, afgelopen week: {disc_week.get('added', 0)} toegevoegd, "
                      f"{disc_week.get('rejected', 0)} afgewezen"]
    if went_quiet:
        lines += ["", f"Stil geworden sinds gisteren ({len(went_quiet)}): " + ", ".join(went_quiet[:15])
                  + (" …" if len(went_quiet) > 15 else "")]
    if problems:
        lines += ["", f"Meldingen in de log ({len(problems)}):"] + ["  " + p[:160] for p in problems[:8]]
    lines += ["", "https://mixil74.github.io/dansplan/"]

    hist = hist + [now]   # one entry per run: lets us see at which hour the free key copes best
    with open(HIST, "w", encoding="utf-8") as f:
        json.dump(hist[-90:], f, ensure_ascii=False, indent=0)
    stats = {k: v for k, v in now.items() if k != "live"}
    stats.update(tonight=tonight, amsterdam_week=ams, problems=len(problems), subject=
                 f"Dansplan: {week} feesten deze week, {tonight} vanavond", text="\n".join(lines))
    with open(os.path.join(out_dir, "stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=1)
    return stats
