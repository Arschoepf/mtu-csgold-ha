#!/usr/bin/env python3
"""Watches the card-tap ledger for new entries.

Usage:
    python3 tap-manager.py [--interval SECONDS]

Requires credentials on first run:  python3 cardservices-query.py --login
"""

import argparse
import json
import os
import subprocess
import sys
import time

script_dir = os.path.dirname(os.path.abspath(__file__))
script_name = os.path.join(script_dir, "cardservices-query.py")
balance_script = os.path.join(script_dir, "balance-check.py")
log_path = os.path.join(script_dir, "tap_log.jsonl")
state_path = os.path.join(script_dir, "tap_state.json")
settings_path = os.path.join(script_dir, "settings.json")

parser = argparse.ArgumentParser(description="Watch for new card taps")
parser.add_argument("--interval", type=int, default=5,
                    help="Seconds between ledger checks (default: 5)")
args = parser.parse_args()

# Friendly name for notifications, if configured
cardholder = "Cardholder"
if os.path.exists(settings_path):
    try:
        with open(settings_path) as f:
            cardholder = json.load(f).get("username") or cardholder
    except (json.JSONDecodeError, OSError):
        pass


def load_last_tap():
    """Restore the last-seen tap so restarts don't re-notify."""
    if os.path.exists(state_path):
        try:
            with open(state_path) as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return None


def save_last_tap(entry):
    with open(state_path, "w") as f:
        json.dump(entry, f)
    os.chmod(state_path, 0o600)


def icon_for(result, description):
    if result == "Approved":
        return '🟦' if description == "MP Tran" else '🟩'
    return '🟥'


def check_balances():
    """Run the balance checker once and echo its output."""
    completed = subprocess.run(
        [sys.executable, balance_script],
        text=True, capture_output=True)

    if completed.stdout.strip():
        print(completed.stdout.rstrip())
    if completed.stderr.strip():
        sys.stderr.write(completed.stderr)


def check_ledger():
    """Run the scraper once; return the newest ledger entry, or None."""
    completed = subprocess.run(
        [sys.executable, script_name],
        text=True, capture_output=True)

    if completed.stderr.strip():
        sys.stderr.write(completed.stderr)
        return None

    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError:
        sys.stderr.write("Could not parse scraper output as JSON.\n")
        return None

    return data[0] if data else None


def main():
    last_entry = load_last_tap()
    print(f"Watching for new card taps every {args.interval}s. Ctrl-C to stop.", flush=True)

    while True:
        current = check_ledger()

        if current and current != last_entry:
            print(flush=True)
            print("*** Last Entry has changed: ***", flush=True)

            with open(log_path, "a") as f:
                f.write(json.dumps(current) + "\n")
            save_last_tap(current)

            title = icon_for(current.get("Result"), current.get("Description")) \
                + " Card used at " + current.get("Location", "?")
            message = current.get("Result", "?") + ": " + current.get("Tran Date", "?")
            print(title, flush=True)
            print(message, flush=True)

            # A new swipe just happened — check balances/meal swipes too
            print("--- Balances after swipe ---", flush=True)
            check_balances()

            last_entry = current
        elif not current:
            pass  # nothing new / fetch failed (error already printed)

        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")