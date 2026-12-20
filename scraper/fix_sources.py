"""Clean up sources that broke: renamed or private Instagram accounts, dead or moved websites.

For every Instagram account that Meta answers with "Invalid user id", and every agenda site that
answers 404 or no longer resolves, Gemini (with Google Search) looks for the current handle or
address. Found and verified: the config is updated. Not found: the source is removed. Sites that
refuse us (403) are removed without searching: they don't want to be read.

    FIX_IG="br020 clubraum" FIX_SITES="Whitehouse,Now&Wow" FIX_DROP="NAR,Volta" python -m scraper.fix_sources
Report: data/fix_report.md
"""
import os
import re

from .common import Http
from . import suggestions as sg

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "config.yaml")
REPORT = os.path.join(ROOT, "data", "fix_report.md")


def log(msg):
    print(msg, flush=True)


def block_bounds(lines, start):
    """A list item runs from its '- ' line to the next line indented no deeper than that dash."""
    ind = len(lines[start]) - len(lines[start].lstrip())
    end = start + 1
    while end < len(lines) and lines[end].strip() and len(lines[end]) - len(lines[end].lstrip()) > ind:
        end += 1
    return start, end


def find_item(lines, key, value):
    pat = re.compile(rf'^\s*- {key}: "?{re.escape(value)}"?\s*$', re.I)
    for i, l in enumerate(lines):
        if pat.match(l):
            return i
    return None


def item_field(lines, i, field):
    a, b = block_bounds(lines, i)
    for l in lines[a:b]:
        m = re.match(rf'^\s+(?:- )?{field}: "?(.*?)"?\s*$', l)
        if m:
            return m.group(1)
    return None


def main():
    http = Http(delay=1)
    with open(CONFIG, encoding="utf-8") as f:
        lines = f.read().split("\n")
    report = []

    for handle in os.environ.get("FIX_IG", "").split():
        i = find_item(lines, "handle", handle)
        if i is None:
            continue
        name = item_field(lines, i, "name") or handle
        log(f"@{handle} ({name}): zoeken naar het huidige account")
        found = sg.lookup_name(http, f"{name} instagram", "Instagram account renamed or gone; find the current one", search=True)
        new = (found or {}).get("instagram")
        new = str(new).lstrip("@").lower() if new else None
        if new and new != handle.lower():
            lines[i] = lines[i].replace(handle, new)
            report.append(f"- @{handle} → @{new} ({name})")
        else:
            a, b = block_bounds(lines, i)
            del lines[a:b]
            report.append(f"- @{handle} ({name}) verwijderd: geen leesbaar account meer gevonden")

    for name in [x.strip() for x in os.environ.get("FIX_SITES", "").split(",") if x.strip()]:
        i = find_item(lines, "name", name)
        if i is None:
            continue
        city = item_field(lines, i, "city") or ""
        log(f"{name} ({city}): zoeken naar de huidige website")
        found = sg.lookup_name(http, f"{name} {city}", "Website moved; find the current site of this venue", search=True)
        url = (found or {}).get("website")
        a, b = block_bounds(lines, i)
        if url:
            for j in range(a, b):
                if re.match(r"^\s+url: ", lines[j]):
                    lines[j] = re.sub(r"url: .*", f"url: {url}", lines[j])
            lines[a:b] = [l for l in lines[a:b] if not re.match(r"^\s+agenda: ", l)]
            report.append(f"- {name}: nieuwe site {url}")
        else:
            del lines[a:b]
            report.append(f"- {name} verwijderd: geen werkende site gevonden")

    for name in [x.strip() for x in os.environ.get("FIX_DROP", "").split(",") if x.strip()]:
        i = find_item(lines, "name", name)
        if i is not None:
            a, b = block_bounds(lines, i)
            del lines[a:b]
            report.append(f"- {name} verwijderd")

    with open(CONFIG, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(report) + "\n")
    log("\n".join(report))


if __name__ == "__main__":
    main()
