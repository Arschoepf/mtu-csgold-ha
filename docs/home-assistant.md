# MTU CS Gold — Home Assistant Integration

Unofficial Home Assistant custom integration for **Illumia CS Gold WebCard
Center** (`cardservices.mtu.edu`): monitor card taps, account balances, and
meal-plan swipes for one or more MTU card accounts, entirely inside Home
Assistant — no external scripts or cron jobs. One config entry per person,
so multiple cardholders can be monitored in parallel.

> **Disclaimer:** unofficial project, not affiliated with Michigan
> Technological University, Illumia, or Home Assistant. You need a valid MTU
> account; the integration polls the campus server over your credentials, so
> keep polling intervals reasonable and out of campus-business-hours extremes
> if you monitor many accounts. Use at your own risk.

## Requirements

- Home Assistant **2026.3 or newer** (older versions work but won't display
  the integration icon — custom-integration brand images require 2026.3+)
- An MTU account whose card activity you're allowed to view

## Install

**Marketplace (Home Assistant 2026.11+):** Settings → Marketplace →
**Add from link**, enter `Arschoepf/mtu-csgold-ha`, then install the
integration from the repository page and restart if prompted.

**Manual (any HA version):** copy the integration folder into your
Home Assistant config and restart:

```bash
cp -R custom_components/mtu_csgold /config/custom_components/
```

### Setup

1. Go to **Settings → Devices & Services → Add Integration → "MTU CS
   Gold"**. Enter the MTU username, password, and tap poll interval
   (default 5 s, minimum 5 s). Credentials are verified against the live
   site during setup, so a typo fails immediately with a clear error.
2. Repeat for each additional person you want to monitor.

If the integration icon doesn't appear on the integrations page right after
a restart, do a hard refresh (Cmd+Shift+R) — brand images are cached by the
frontend.

## Entities (per configured account)

| Entity | Description |
|---|---|
| `event.<username>_cs_gold_tap_event` | Event entity. Fires an event for every **new** card tap. The event *type* is the site's Description field (e.g. `SV&C Tran`, `MP Tran`, `Approved`) — types accumulate dynamically as new ones appear. Full tap data (`username`, `Tran Date`, `Location`, `Result`, `Description`, `detected_at`) is attached as event/state attributes. |
| `sensor.<username>_cs_gold_tap_location` | State = **location** of the most recent tap; description/result/date are attributes. (Home Assistant's `EventEntity` state is hardcoded to a timestamp in core, so this companion sensor is how location-as-state reaches the frontend.) |
| `sensor.<username>_cs_gold_<entry>_balance` | One sensor per balance entry (e.g. `sensor.<username>_cs_gold_added_dining_dollars_balance`). Dollar amounts get a monetary device class with a `USD` unit (rendered `$32.54` under an en-US locale); meal counts are unitless integers. Entities appear/disappear automatically as entries change on the site. |

The first poll after (re)start only seeds the baseline — historical taps do
**not** fire events, so restarting HA won't spam your automations.

## Reconfiguring

Each entry has a **Configure** button (Settings → Devices & Services → MTU
CS Gold → your entry → Configure) with these knobs:

| Field | Default | Notes |
|---|---|---|
| MTU password | *(blank = keep current)* | Validated against the live site before saving |
| Tap ledger poll interval | 5 s | Minimum 5 s |
| Balance poll interval | 900 s (15 min) | Balances also refresh immediately after any new tap |
| Idle poll interval | 60 s | See idle semantics below; `0` disables idle stretching |
| Idle buffer | 1800 s (30 min) | Quiet period required before idle stretching kicks in |
| Reload all accounts after saving | on | Also reloads every other account entry on save |

The **username is intentionally not editable** — it identifies the account
and is baked into every entity's unique ID. To monitor a different account,
add a second config entry.

### Idle semantics

Polling relaxes only while an account is *quiet*; any new tap snaps polling
back to the tap interval and restarts the quiet clock. The quiet clock
starts at HA startup (so accounts with zero taps still relax).

| `idle_interval` | `idle_after` | Behavior |
|---|---|---|
| `0` | any | Idle stretching **off** — always poll at the tap interval |
| `> 0` | `> 0` | Normal: after `idle_after` seconds of quiet, poll at `idle_interval`; a new tap snaps back to the tap interval and resets the clock |
| `> 0` | `0` | Degenerate: every moment counts as quiet, so polling runs at `idle_interval` permanently and the tap interval is ignored |

## Example automation

```yaml
automation:
  - alias: "Card tap notification"
    trigger:
      # Fire on any tap for this user, regardless of Description type:
      - platform: event
        event_data:
          username: your_username
    action:
      - service: notify.persistent_notification
        data:
          title: "Card tap"
          message: >-
            {{ trigger.event.data.Description }} —
            {{ trigger.event.data.Result }} at
            {{ trigger.event.data.Location }}
            ({{ trigger.event.data['Tran Date'] }})
```

To trigger only on specific transaction types, match them as `event_type`
(e.g. `event_type: "MP Tran"`). Event types with spaces or symbols work on
the bus but should be quoted in YAML.

## Polling efficiency

Measured against the live site (2026-12-16): `access_view.php` returns
~28.5 KB and `welcome.php` ~8 KB **per request**. The server sends no
`Content-Encoding` (no gzip) and no `ETag`/`Last-Modified`, so the
per-request byte count cannot be reduced or conditionally cached from the
client — the only lever is request *frequency*. The integration therefore:

- **Polls balances on a separate, slow cadence** (default 15 min) — plus an
  immediate refresh whenever new taps are detected, so post-tap freshness is
  unaffected.
- **Idle stretching** with a configurable quiet threshold (see table above).
- **Per-entry connection pooling**: each entry keeps warm HTTP keep-alive
  connections for its polls instead of handshaking every time.
- **Startup jitter + per-user exponential backoff** keep multi-user restarts
  and error storms from spiking the campus server.

With defaults, an actively-used account costs ~12 ledger requests/min
(~5.7 KB/s) plus 1 balance request per 15 min; a quiet account settles to
~1 ledger request/min.

## Design notes (multi-user efficiency)

- Each config entry owns its **own connector, session, and cookie jar**.
  Entries must never share an aiohttp connector: closing any session closes
  its connector as a side effect, and sessions constructed on a closed
  connector are born closed (`RuntimeError: Session is closed`).
- Errors (network, auth, site changes) trigger exponential backoff per
  user, capped at 10 minutes; an expired session triggers silent
  re-authentication.
- Balance fetches are best-effort: a balances failure never suppresses tap
  events.

## Security note

Passwords entered in the config flow are stored by Home Assistant in its
`.storage` area (plain JSON on disk, protected by OS-level file permissions).
If that's a concern for your deployment, consult your HA admin before adding
entries.

## Auth flow reference

Reverse-engineered against Illumia CS Gold WebCard Center v8.00.17:
`GET /login/ldap.php` sets the session cookie (`defaultlang`) and embeds
`var __sesstok = '...'`; posting `user`, `pass`, and `__sesstok` to the
same URL authenticates the session.