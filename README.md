# MTU CS Gold tools

Unofficial tools for auditing card activity on Michigan Technological
University's **Illumia CS Gold WebCard Center**
(`cardservices.mtu.edu`): card taps (door access ledger), account
balances, and meal-plan swipes.

> **Disclaimer:** unofficial project, not affiliated with Michigan
> Technological University, Illumia, or Home Assistant/Nabu Casa. You
> need a valid MTU account, and you should only monitor activity you're
> authorized to view. Use at your own risk and keep polling polite.

Two ways to use it:

| | Best for | Where |
|---|---|---|
| **Home Assistant integration** | Dashboards, automations, always-on monitoring | [`custom_components/mtu_csgold/`](docs/home-assistant.md) |
| **CLI tools** | Terminal audits, cron jobs, non-HA setups | below |

## Home Assistant integration

Self-contained custom integration — see the
[detailed docs](docs/home-assistant.md) for the entity reference, polling
options, and idle semantics.

### Install via the Marketplace (Home Assistant 2026.11+)

**Settings → Marketplace → Add from link**, then enter
`Arschoepf/mtu-csgold-ha` (or the full GitHub URL). The repository is
Marketplace-ready (`hacs.json` + root `custom_components/` layout).

### Manual install (any HA version)

Copy `custom_components/mtu_csgold` into your Home Assistant config's
`custom_components/` folder and restart.

## CLI tools

| File | Purpose |
|---|---|
| `cli/csauth.py` | Shared auth/session handling (macOS Keychain, `__sesstok` login, persisted session cookie) |
| `cli/cardservices-query.py` | Fetches the card-tap ledger (`access_view.php`) |
| `cli/balance-check.py` | Fetches account balances + meal-plan swipes (`welcome.php`) |
| `cli/tap-manager.py` | Watches the ledger; logs new taps and checks balances after each swipe |

### First-time setup (one command)

```bash
python3 cli/cardservices-query.py --login
```

This prompts for your MTU username and password, stores the password in the
macOS Keychain (never on disk in plaintext), and verifies the login works.
The site's login requires a per-page anti-CSRF token (`__sesstok`) that the
scripts fetch automatically — no manual cookie exports.

### Usage

```bash
# Print the tap ledger as JSON to the terminal
python3 cli/cardservices-query.py

# Save as CSV / TSV
python3 cli/cardservices-query.py -f csv -o taps.csv
python3 cli/cardservices-query.py -f tsv -o taps.tsv

# Watch continuously for new taps (appends each new entry to cli/tap_log.jsonl;
# also runs balance-check after every newly detected swipe)
python3 cli/tap-manager.py            # checks every 5 s
python3 cli/tap-manager.py --interval 60

# Balances / meal swipes
python3 cli/balance-check.py                  # one-shot, human-readable
python3 cli/balance-check.py --json           # one-shot, JSON
python3 cli/balance-check.py --watch           # every 15 min (default)
python3 cli/balance-check.py --watch --interval 900
```

Change detection: `balance-check.py --watch` only alerts (and logs) when a
balance or meal count actually changes. The last-known values live in
`balance_state.json` and the last-seen tap in `tap_state.json`, so neither
watcher re-notifies on startup.

Credentials can also come from environment variables, which overrides the
Keychain (useful for cron/automation):

```bash
export CARDSERVICES_USER=your_username
export CARDSERVICES_PASS=your_password
```

### Legacy mode

The old exported-cookie flow still works if you ever need it:

```bash
python3 cli/cardservices-query.py -i cookie.json
```

## Notes

- The session token flow was reverse-engineered 2026-12-16 against Illumia
  CS Gold WebCard Center v8.00.17: `GET /login/ldap.php` sets the session
  cookie (`defaultlang`, a random session id) → scrape the per-page CSRF
  token `var __sesstok` → `POST user, pass, __sesstok`. The CLI session
  cookie is persisted to `session_cookies.json` (chmod 600) so polling
  doesn't re-authenticate on every run; when it expires, the scripts log in
  again automatically.
- If the site changes its login page again, the scripts fail loudly with a
  message instead of silently producing empty output.
- Runtime files (`session_cookies.json`, `settings.json`, state/log files)
  are gitignored — never commit them.

## License

MIT — see [LICENSE](LICENSE).