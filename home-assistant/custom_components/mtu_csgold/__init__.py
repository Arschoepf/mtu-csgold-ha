"""The MTU CS Gold integration."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN, CONF_USERNAME, CONF_PASSWORD
from .api import CSGoldUserClient
from .coordinator import CSGoldCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["sensor", "event"]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.setdefault(DOMAIN, {})

    username = entry.data[CONF_USERNAME]
    # Each entry owns its connector+session (see api.py): aiohttp closes a
    # shared connector as a side effect of session.close(), which would
    # kill every other entry's sessions.
    client = CSGoldUserClient(username, entry.data[CONF_PASSWORD])

    # Validate credentials up front so bad logins surface in the UI instead
    # of silently backing off forever. On failure, close the client so its
    # connector/session don't leak across HA's setup retries.
    try:
        await client.login()
    except Exception:
        await client.close()
        raise

    coordinator = CSGoldCoordinator(hass, entry, client, username)
    hass.data[DOMAIN][entry.entry_id] = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    await coordinator.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when options (e.g. poll interval) change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        coordinator = hass.data[DOMAIN].pop(entry.entry_id, None)
        if coordinator is not None:
            await coordinator.async_stop()
            # Closes this entry's own session + connector only
            await coordinator.client.close()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await async_unload_entry(hass, entry)