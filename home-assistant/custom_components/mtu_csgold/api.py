"""Async client for the Illumia CS Gold WebCard Center.

Authentication flow (reverse-engineered against v8.00.17):
  1. GET /login/ldap.php — the server sets the session cookie
     (`defaultlang`, a random session id) and embeds a per-page
     anti-CSRF token: `var __sesstok = '...'`.
  2. POST user + pass + __sesstok to the same URL.

Each CSGoldUserClient owns its own TCPConnector + ClientSession + cookie
jar. Entries must NOT share a connector: aiohttp closes the connector as
a side effect of ClientSession.close(), which would kill every other
entry's sessions (they'd be born closed -> "Session is closed").
"""

from __future__ import annotations

import logging
import re

import aiohttp
from bs4 import BeautifulSoup

from .const import BASE, LOGIN_PATH, LEDGER_PATH, WELCOME_PATH

_LOGGER = logging.getLogger(__name__)

SESTOK_RE = re.compile(r"var __sesstok = '([^']+)'")


class CSGoldError(Exception):
    """Base error for the CS Gold client."""


class AuthError(CSGoldError):
    """Login failed or credentials were rejected."""


def _clean(text: str) -> str:
    return " ".join(text.split())


class CSGoldUserClient:
    """Per-user authenticated client for cardservices.mtu.edu."""

    def __init__(
        self,
        username: str,
        password: str,
        connector: aiohttp.TCPConnector | None = None,
    ) -> None:
        self._username = username
        self._password = password
        # Each client owns BOTH its connector and its session. Sharing a
        # connector across entries is unsafe: aiohttp closes the connector
        # when any session using it is closed, and sessions constructed on
        # a closed connector are born closed ("Session is closed").
        self._connector = connector or aiohttp.TCPConnector(limit=10)
        self._session = aiohttp.ClientSession(
            connector=self._connector,
            timeout=aiohttp.ClientTimeout(total=30),
            headers={
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
                "User-Agent": (
                    "Home Assistant MTU CS Gold integration"
                ),
            },
        )
        self._authenticated = False

    async def close(self) -> None:
        await self._session.close()
        await self._connector.close()

    # ------------------------------------------------------------ auth

    async def login(self) -> None:
        """Authenticate and mark the session as ready."""
        session = self._session

        async with session.get(BASE + LOGIN_PATH) as resp:
            html = await resp.text()
            m = SESTOK_RE.search(html)
            if not m:
                raise AuthError(
                    "Could not find the __sesstok token on the login page; "
                    "the site login flow may have changed."
                )
            token = m.group(1)

        async with session.post(
            BASE + LOGIN_PATH,
            data={"user": self._username, "pass": self._password, "__sesstok": token},
            headers={"Content-Type": "application/x-www-form-urlencoded",
                     "Referer": BASE + LOGIN_PATH},
        ) as resp:
            await resp.read()  # follow/discard the 302

        # Verify: the ledger page must not bounce us back to login.
        async with session.get(BASE + LEDGER_PATH) as resp:
            await resp.read()
            if "/login/" in str(resp.url):
                raise AuthError("Login failed: credentials were rejected.")

        self._authenticated = True
        _LOGGER.debug("CS Gold login succeeded for %s", self._username)

    async def _ensure_authenticated(self) -> None:
        if not self._authenticated:
            await self.login()

    async def _get_page(self, path: str) -> str:
        """GET a page, re-authenticating once if the session expired."""
        await self._ensure_authenticated()
        async with self._session.get(BASE + path) as resp:
            html = await resp.text()
            final_url = str(resp.url)

        if "/login/" in final_url or "Your session has expired" in html:
            _LOGGER.debug("CS Gold session expired for %s; re-authenticating",
                          self._username)
            await self.login()
            async with self._session.get(BASE + path) as resp:
                html = await resp.text()
                final_url = str(resp.url)
            if "/login/" in final_url:
                raise AuthError("Re-authentication failed.")

        return html

    # ------------------------------------------------------------ data

    async def fetch_ledger(self) -> list[dict[str, str]]:
        """Return the card-tap ledger as a list of row dicts."""
        html = await self._get_page(LEDGER_PATH)
        soup = BeautifulSoup(html, "html.parser")
        table = soup.find("table", {"id": "ledger"})
        if table is None:
            # Page fetched fine but no ledger: treat as auth problem so the
            # coordinator retries with a fresh login later.
            raise CSGoldError('Ledger table not found on access_view page.')

        headers: list[str] | None = None
        rows: list[dict[str, str]] = []
        for tr in table.find_all("tr"):
            cells = tr.find_all(["th", "td"])
            if not headers:
                headers = [c.get_text(strip=True) for c in cells]
            else:
                rows.append({h: c.get_text(strip=True) for h, c in zip(headers, cells)})
        return rows

    async def fetch_balances(self) -> dict[str, dict[str, str]]:
        """Return {"accounts": {name: value}, "meals": {name: value}}."""
        html = await self._get_page(WELCOME_PATH)
        soup = BeautifulSoup(html, "html.parser")
        main = soup.find("main") or soup

        result: dict[str, dict[str, str]] = {"accounts": {}, "meals": {}}
        for table in main.find_all("table"):
            header_cells = [th.get_text(strip=True).lower()
                            for th in table.find_all("th")]
            is_accounts = "balance" in header_cells
            is_meals = any("meal" in h for h in header_cells)
            if not (is_accounts or is_meals):
                continue
            section = "accounts" if is_accounts else "meals"
            for tr in table.find_all("tr"):
                cells = tr.find_all(["th", "td"])
                if len(cells) < 2:
                    continue
                name = _clean(cells[0].get_text())
                value = _clean(cells[1].get_text())
                if not name or name.lower() in ("account", "meal plan"):
                    continue
                result[section][name] = value
        return result