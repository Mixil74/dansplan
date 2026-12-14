"""Small text edits to config.yaml that keep its comments (yaml.dump would drop them)."""
import json
import re


def _q(v):
    return json.dumps(v, ensure_ascii=False)


def insert_ig_account(path, acc):
    """Append an account to instagram.accounts. acc: handle, name, and optionally city, venue, note."""
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")
    block = [f"    - handle: {acc['handle']}", f"      name: {_q(acc.get('name') or acc['handle'])}"]
    for k in ("venue", "city", "note"):
        if acc.get(k):
            block.append(f"      {k}: {_q(acc[k])}")
    start = next(i for i, l in enumerate(lines) if l.startswith("instagram:"))
    acc_line = next(i for i in range(start + 1, len(lines)) if re.match(r"\s+accounts:", lines[i]))
    if lines[acc_line].strip() == "accounts: []":
        lines[acc_line] = "  accounts:"
        lines[acc_line + 1:acc_line + 1] = block
    else:
        end = len(lines)
        for i in range(acc_line + 1, len(lines)):
            if lines[i] and not lines[i].startswith(" ") and not lines[i].startswith("#"):
                end = i
                break
        while end > acc_line + 1 and not lines[end - 1].strip():
            end -= 1
        lines[end:end] = block
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
