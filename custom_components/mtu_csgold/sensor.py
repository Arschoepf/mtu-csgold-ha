"""Sensor platforms for the MTU CS Gold integration.

1. One entity per CS Gold balance entry. Entity naming produces the
   requested pattern, e.g. for username "arschoep" and balance entry
   "Added Dining Dollars":

       sensor.arschoep_cs_gold_added_dining_dollars_balance

   Entities are created dynamically as balance entries appear, and removed
   when they disappear from the site.

2. One "tap location" sensor per user whose STATE is the tap location —
   Home Assistant's EventEntity.state is @final in core (always a
   timestamp), so this is how location-as-state reaches the frontend:

       sensor.arschoep_cs_gold_tap_location
"""
from __future__ import annotations

import logging
import re

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import CSGoldCoordinator

_LOGGER = logging.getLogger(__name__)

MONEY_RE = re.compile(r"^\$[\d,]+(?:\.\d+)?$")


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def _parse_value(raw: str):
    """'$32.54' -> 32.54, '3' -> 3, otherwise the raw string."""
    if MONEY_RE.match(raw):
        return float(raw.replace("$", "").replace(",", ""))
    try:
        return int(raw)
    except (TypeError, ValueError):
        return raw


class CSGoldBalanceSensor(SensorEntity):
    """A single balance/meal-swipe entry for one user."""

    _attr_has_entity_name = False

    def __init__(self, coordinator: CSGoldCoordinator, section: str, name: str):
        self._coordinator = coordinator
        self._section = section
        self._name = name
        self._attr_unique_id = f"{coordinator.username}-{section}-{_slug(name)}"
        self._attr_name = f"{coordinator.username} CS Gold {name} Balance"
        self._attr_native_value = None
        self._remove_listener = None

        if section == "accounts":
            self._attr_device_class = SensorDeviceClass.MONETARY
            self._attr_state_class = None
            # The frontend formats monetary states as currency using
            # unit_of_measurement as the ISO 4217 currency code. With
            # "USD" and an en-US locale the state renders as "$32.54".
            self._attr_native_unit_of_measurement = "USD"
            self._attr_icon = "mdi:cash"
        else:
            self._attr_device_class = None
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_icon = "mdi:food"

    async def async_added_to_hass(self) -> None:
        # Push updates from the coordinator
        self._remove_listener = self._coordinator.async_add_balance_listener(
            self._on_balances)
        # Seed with current data if available
        self._on_balances(self._coordinator.balances)

    async def async_will_remove_from_hass(self) -> None:
        if self._remove_listener is not None:
            self._remove_listener()
            self._remove_listener = None

    @callback
    def _on_balances(self, balances: dict) -> None:
        section = getattr(self, "_section", None)
        value = balances.get(section, {}).get(self._name)
        if value is None:
            # Entry disappeared from the site
            self._attr_native_value = None
            self.async_write_ha_state()
            return
        self._attr_native_value = _parse_value(value)
        self.async_write_ha_state()


class CSGoldTapLocationSensor(SensorEntity):
    """State = location of the most recent tap; details in attributes."""

    _attr_has_entity_name = False
    _attr_icon = "mdi:card-account-details-outline"

    def __init__(self, coordinator: CSGoldCoordinator):
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.username}-tap-location"
        self._attr_name = f"{coordinator.username} CS Gold Tap Location"
        self._tap: dict | None = None
        self._remove_listener = None

    async def async_added_to_hass(self) -> None:
        self._remove_listener = self._coordinator.async_add_tap_listener(
            self._on_tap)

    async def async_will_remove_from_hass(self) -> None:
        if self._remove_listener is not None:
            self._remove_listener()
            self._remove_listener = None

    @callback
    def _on_tap(self, tap: dict) -> None:
        self._tap = tap
        self.async_write_ha_state()

    @property
    def state(self) -> str | None:
        if self._tap is None:
            return None  # unknown until the first tap of the session
        return self._tap.get("Location") or "unknown"

    @property
    def extra_state_attributes(self) -> dict:
        if self._tap is None:
            return {}
        return {
            "description": self._tap.get("Description"),
            "result": self._tap.get("Result"),
            "tran_date": self._tap.get("Tran Date"),
            "detected_at": self._tap.get("detected_at"),
        }


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: CSGoldCoordinator = hass.data[DOMAIN][entry.entry_id]

    known: set[tuple[str, str]] = set()
    entities: list[CSGoldBalanceSensor] = []

    @callback
    def _sync_entities(balances: dict) -> None:
        new = []
        for section in ("accounts", "meals"):
            for name in balances.get(section, {}):
                key = (section, name)
                if key not in known:
                    known.add(key)
                    new.append(CSGoldBalanceSensor(coordinator, section, name))
        if new:
            _LOGGER.info("Adding %d CS Gold balance sensor(s) for %s",
                         len(new), coordinator.username)
            async_add_entities(new)

    # Seed from whatever the coordinator already has, then track changes
    _sync_entities(coordinator.balances)
    entry.async_on_unload(
        coordinator.async_add_balance_listener(_sync_entities))

    # Companion tap-location sensor: state = location of the newest tap
    async_add_entities([CSGoldTapLocationSensor(coordinator)])