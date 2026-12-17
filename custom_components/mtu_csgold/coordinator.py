"""Polling coordinator for one CS Gold user account.

Efficiency notes for running many users in parallel:
  * All user clients share a single aiohttp TCPConnector (connection pool).
  * Each user polls on its own interval with startup jitter, so restarts
    don't produce a thundering herd against the campus server.
  * Network/auth errors trigger exponential backoff (capped at 10 min).
  * The first poll after startup only seeds the baseline — no tap events
    are fired for historical ledger entries.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from datetime import datetime
from typing import Callable, Any

from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry

from .api import CSGoldUserClient, CSGoldError
from .const import (
    CONF_TAP_INTERVAL,
    CONF_BALANCE_INTERVAL,
    CONF_IDLE_INTERVAL,
    CONF_IDLE_AFTER,
    DEFAULT_TAP_INTERVAL,
    DEFAULT_BALANCE_INTERVAL,
    DEFAULT_IDLE_INTERVAL,
    DEFAULT_IDLE_AFTER,
    MAX_BACKOFF_INTERVAL,
    MIN_TAP_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

TapListener = Callable[[dict[str, Any]], None]
BalanceListener = Callable[[dict[str, dict[str, str]]], None]


class CSGoldCoordinator:
    """Polls one user's ledger + balances and notifies listeners."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: CSGoldUserClient,
        username: str,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._client = client
        self.username = username
        self._tap_listeners: list[TapListener] = []
        self._balance_listeners: list[BalanceListener] = []
        self._seen_taps: set[str] | None = None  # None = not seeded yet
        self._task: asyncio.TimerHandle | asyncio.Task | None = None
        self._running = False
        self._consecutive_errors = 0
        self.last_error: str | None = None
        self.last_update: datetime | None = None
        self.balances: dict[str, dict[str, str]] = {"accounts": {}, "meals": {}}

        # Polling intervals. Options override the setup-time data.
        self._tap_interval = max(
            int(entry.options.get(CONF_TAP_INTERVAL,
                                 entry.data.get(CONF_TAP_INTERVAL, DEFAULT_TAP_INTERVAL))),
            MIN_TAP_INTERVAL,
        )
        # welcome.php (balances) is a separate, slower cadence: the ledger
        # is what drives events, and balances only change as a result of
        # taps (or external top-ups), so they don't need 5s freshness.
        self._balance_interval = max(
            int(entry.options.get(CONF_BALANCE_INTERVAL,
                                 entry.data.get(CONF_BALANCE_INTERVAL, DEFAULT_BALANCE_INTERVAL))),
            MIN_TAP_INTERVAL,
        )
        # Idle stretch: when no new taps have been seen for _idle_after
        # seconds (default 30 min), relax polling to _idle_interval
        # (0 disables). Resets instantly on the next tap, so audit
        # responsiveness is unaffected during activity.
        self._idle_interval = max(
            int(entry.options.get(CONF_IDLE_INTERVAL,
                                 entry.data.get(CONF_IDLE_INTERVAL, DEFAULT_IDLE_INTERVAL))),
            0,
        )
        # Quiet period required before the idle stretch kicks in
        self._idle_after = max(
            int(entry.options.get(CONF_IDLE_AFTER,
                                 entry.data.get(CONF_IDLE_AFTER, DEFAULT_IDLE_AFTER))),
            0,
        )
        # Anchor the quiet clock at startup so accounts with zero taps
        # (vacation, deactivated card) still stretch after idle_after
        # instead of polling at tap_interval forever.
        self._last_activity: float | None = time.monotonic()
        self._last_balance_fetch: float = -1e9

    # ------------------------------------------------------------ accessors

    @property
    def client(self) -> CSGoldUserClient:
        return self._client

    # ------------------------------------------------------------ lifecycle

    async def async_start(self) -> None:
        self._running = True
        # Stagger the first poll so multi-user setups don't all hit at once
        await asyncio.sleep(random.uniform(0.5, 5.0))
        self._task = self._hass.async_create_background_task(
            self._poll_loop(), f"mtu_csgold_{self.username}")

    async def async_stop(self) -> None:
        self._running = False
        task = self._task
        self._task = None
        if task is not None:
            if hasattr(task, "cancel"):
                task.cancel()
            else:  # TimerHandle
                task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass

    # ------------------------------------------------------------ listeners

    def async_add_tap_listener(self, listener: TapListener) -> Callable[[], None]:
        self._tap_listeners.append(listener)
        return lambda: self._tap_listeners.remove(listener)

    def async_add_balance_listener(self, listener: BalanceListener) -> Callable[[], None]:
        self._balance_listeners.append(listener)
        return lambda: self._balance_listeners.remove(listener)

    # ------------------------------------------------------------ polling

    def _tap_key(self, tap: dict[str, str]) -> str:
        return "|".join(tap.get(k, "") for k in
                        ("Tran Date", "Location", "Result", "Description"))

    def _current_delay(self) -> float:
        """Tap-poll delay, relaxed while the account is quiet."""
        if (self._idle_interval
                and self._last_activity is not None
                and time.monotonic() - self._last_activity >= self._idle_after):
            return float(self._idle_interval)
        return float(self._tap_interval)

    async def _poll_loop(self) -> None:
        while self._running:
            try:
                await self._poll_once()
                self._consecutive_errors = 0
                self.last_error = None
                delay = self._current_delay()
            except Exception as err:  # noqa: BLE001
                self._consecutive_errors += 1
                self.last_error = str(err)
                _LOGGER.warning("CS Gold poll failed for %s (%s); backing off",
                                self.username, err)
                delay = min(self._tap_interval * (2 ** min(self._consecutive_errors, 5)),
                            MAX_BACKOFF_INTERVAL)
            await asyncio.sleep(delay + random.uniform(0, min(delay * 0.1, 5)))

    async def _poll_once(self) -> None:
        # Ledger first — it's the thing that drives events.
        ledger = await self._client.fetch_ledger()

        first_seed = self._seen_taps is None
        if first_seed:
            self._seen_taps = set()

        assert self._seen_taps is not None
        new_taps: list[dict[str, str]] = []
        for tap in ledger:
            key = self._tap_key(tap)
            if key not in self._seen_taps:
                self._seen_taps.add(key)
                if not first_seed:
                    new_taps.append(tap)

        if new_taps:
            self._last_activity = time.monotonic()

        # Balances run on their own slower cadence, plus an immediate
        # refresh whenever new taps were seen (a tap usually changes them).
        # Best-effort: a balance failure must not suppress tap events.
        now = time.monotonic()
        if (now - self._last_balance_fetch >= self._balance_interval) or new_taps:
            try:
                balances = await self._client.fetch_balances()
                self._last_balance_fetch = time.monotonic()
                self.balances = balances
                for listener in list(self._balance_listeners):
                    listener(balances)
            except CSGoldError as err:
                _LOGGER.debug("Balance fetch failed for %s: %s", self.username, err)

        if new_taps:
            _LOGGER.info("CS Gold: %d new tap(s) for %s", len(new_taps), self.username)
            for tap in reversed(new_taps):  # oldest first
                enriched = dict(tap)
                enriched["username"] = self.username
                enriched["detected_at"] = datetime.now().isoformat(timespec="seconds")
                for listener in list(self._tap_listeners):
                    listener(enriched)

        self.last_update = datetime.now()