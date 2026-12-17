#!/usr/bin/env python3
"""Check CS Gold account balances (Dining Dollars etc.) and meal-plan
swipes remaining from the student welcome page.

Usage:
    python3 balance-check.py              # one-shot, human-readable
    python3 balance-check.py --json       # one-shot, JSON on stdout
    python3 balance-check.py --watch      # repeat every --interval seconds
                                          # (default 900 = 15 min)

Every check is appended to balance_log.jsonl (one JSON object per line).
tap-manager.py also invokes this automatically when a new card tap is
detected. Requires credentials: python3 cardservices-query.py --login
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime

from bs4 import BeautifulSoup

import csauth
from csauth import bcolors

_LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "balance_log.jsonl")
_STATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "balance_state.json")


def load_state():
    """Last known {accounts, meals}, so we can detect changes and stay
    quiet on startup."""
    if os.path.exists(_STATE_PATH):
        try:
            with open(_STATE_PATH) as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return None


def save_state(b):
    state = {"accounts": b["accounts"], "meals": b["meals"],
             "updated_at": b["fetched_at"]}
    with open(_STATE_PATH, "w") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.chmod(_STATE_PATH, 0o600)


def diff_states(old, new):
    """Return a list of (section, name, old_value, new_value) tuples."""
    changes = []
    for section in ("accounts", "meals"):
        o, n = old.get(section, {}), new.get(section, {})
        for key in sorted(set(o) | set(n)):
            ov, nv = o.get(key), n.get(key)
            if ov != nv:
                changes.append((section, key, ov, nv))
    return changes


def format_changes(changes):
    lines = ["*** Balance changed ***"]
    for section, key, ov, nv in changes:
        label = "Accounts" if section == "accounts" else "Meals"
        old = ov if ov is not None else "(new)"
        lines.append(f"  [{label}] {key}: {old} \u2192 {nv}")
    return "\n".join(lines)


def fetch_balances():
    """Return {"as_of": str, "accounts": {name: balance}, "meals": {name: count}}."""
    r = csauth.get(csauth.WELCOME_URL)
    soup = BeautifulSoup(r.text, "html.parser")
    main = soup.find("main") or soup

    result = {"fetched_at": datetime.now().isoformat(timespec="seconds"),
              "as_of": None, "accounts": {}, "meals": {}}

    tables = main.find_all("table")
    for table in tables:
        header_cells = [th.get_text(strip=True).lower()
                        for th in table.find_all("th")]
        is_accounts = "balance" in header_cells
        is_meals = any("meal" in h for h in header_cells)
        if not (is_accounts or is_meals):
            continue
        for row in table.find_all("tr"):
            cells = row.find_all(["th", "td"])
            if len(cells) < 2:
                continue
            name = " ".join(cells[0].get_text().split())
            value = " ".join(cells[1].get_text().split())
            if not name or name.lower() in ("account", "meal plan"):
                continue
            if is_accounts:
                result["accounts"][name] = value
            else:
                result["meals"][name] = value

    # Grab the site's own "As of ..." timestamp from the first balance blurb
    text = main.get_text(" ", strip=True)
    i = text.find("As of ")
    if i >= 0:
        j = text.find("Your", i)
        result["as_of"] = (text[i + 6:j] if j > i else text[i + 6:i + 80]).strip().strip(",")

    return result


def format_human(b):
    lines = []
    if b["as_of"]:
        lines.append(f"As of {b['as_of']}")
    if b["accounts"]:
        lines.append("Account balances:")
        for name, value in b["accounts"].items():
            lines.append(f"  {name}: {value}")
    if b["meals"]:
        lines.append("Meal plan swipes:")
        for name, value in b["meals"].items():
            lines.append(f"  {name}: {value}")
    return "\n".join(lines)


def log_entry(b):
    with open(_LOG_PATH, "a") as f:
        f.write(json.dumps(b, ensure_ascii=False) + "\n")


def check_once(log=True):
    """Fetch balances, append to the log if anything changed since the
    last check, and persist the new state. Returns (entry, changes)."""
    b = fetch_balances()
    old = load_state()
    changes = diff_states(old, b) if old is not None else None
    # changes is None on the very first run (no state yet): treat as a change
    if log and (changes is None or changes):
        log_entry(b)
    save_state(b)
    return b, changes


def main():
    parser = argparse.ArgumentParser(description="Check CS Gold balances and meal swipes")
    parser.add_argument("--json", action="store_true", help="Print JSON instead of human-readable output")
    parser.add_argument("--watch", action="store_true", help="Repeat every --interval seconds")
    parser.add_argument("--interval", type=int, default=900,
                        help="Seconds between checks in --watch mode (default: 900 = 15 min)")
    parser.add_argument("--no-log", action="store_true", help="Don't append to balance_log.jsonl")
    args = parser.parse_args()

    if not args.watch:
        try:
            b, _ = check_once(log=not args.no_log)
        except csauth.AuthError as e:
            sys.stderr.write(bcolors.FAIL + f"Auth error: {e}" + bcolors.ENDC + "\n")
            sys.exit(1)
        print(json.dumps(b, ensure_ascii=False, indent=2) if args.json else format_human(b))
        return

    print(f"Watching balances every {args.interval}s (alerts only on changes). Ctrl-C to stop.", flush=True)
    while True:
        try:
            b, changes = check_once(log=not args.no_log)
            if changes is None:
                print()
                print("First check — baseline saved.", flush=True)
                print(format_human(b), flush=True)
            elif changes:
                print()
                print(format_changes(changes), flush=True)
        except csauth.AuthError as e:
            sys.stderr.write(bcolors.FAIL + f"Auth error: {e}" + bcolors.ENDC + "\n")
        except Exception as e:
            sys.stderr.write(bcolors.WARNING + f"Check failed: {e}" + bcolors.ENDC + "\n")
        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")