"""Event platform: a tap-event entity per user.

The entity is named "<username> CS Gold Tap Event", which yields the
entity id:

    event.<username>_cs_gold_tap_event

Each newly detected card tap fires an event whose TYPE is the site's
Description field (e.g. "SV&C Tran", "MP Tran", "Approved"), replacing
the generic "tap" label in the frontend. The full tap
{username, Tran Date, Location, Result, Description, detected_at} is
attached to the event and exposed as state attributes.

Note: Home Assistant's EventEntity.state is @final in core — it is always
the timestamp of the last trigger and cannot be changed by any
integration. For "location as state" in the frontend, see the companion
tap-location sensor in sensor.py.
"""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import CSGoldCoordinator

_LOGGER = logging.getLogger(__name__)


class CSGoldTapLogEvent(EventEntity):
    """Event entity that fires once per newly detected card tap.

    Event types are dynamic: every distinct Description seen on the site
    becomes a valid event type (tracked in _event_type_list, which is
    mutated in place so the base class's cached event_types property
    stays consistent).
    """

    _attr_has_entity_name = False
    _attr_icon = "mdi:card-account-details"

    def __init__(self, coordinator: CSGoldCoordinator):
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.username}-tap-event"
        self._attr_name = f"{coordinator.username} CS Gold Tap Event"
        self._attr_device_class = None
        # Mutable list: new event types are appended in _on_tap
        self._event_type_list: list[str] = []
        self._attr_event_types = self._event_type_list
        self._remove_listener = None

    async def async_added_to_hass(self) -> None:
        self._remove_listener = self._coordinator.async_add_tap_listener(
            self._on_tap)

    async def async_will_remove_from_hass(self) -> None:
        if self._remove_listener is not None:
            self._remove_listener()
            self._remove_listener = None

    @callback
    def _on_tap(self, tap: dict[str, Any]) -> None:
        # Use the site's Description as the event type
        event_type = (tap.get("Description") or "").strip() or "unknown"
        if event_type not in self._event_type_list:
            self._event_type_list.append(event_type)
        self._trigger_event(event_type, tap)
        self.async_write_ha_state()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: CSGoldCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([CSGoldTapLogEvent(coordinator)])