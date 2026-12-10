# Copyright (c) 2026 Michael K. @ Divinity Softworks
# SPDX-License-Identifier: MIT

"""The Isolectra Streda integration.

Makes the devices of an Isolectra Streda installation (Zigbee2MQTT on the Streda box) available in
Home Assistant, over its own connection to the box's MQTT broker.

The box is identified by the IEEE address of its Zigbee coordinator, not by its IP address. When the box
does not answer at its saved address, setup searches the local network for it (read-only, throttled) and
continues at its new address, so entities and automations keep working after an IP change.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import issue_registry as ir

from .const import (
    ACCESS_URL,
    CONF_BASE_TOPIC,
    CONF_COORDINATOR_IEEE,
    DEFAULT_BASE_TOPIC,
    DEFAULT_PORT,
    DOMAIN,
    HOST_CHECK_TIMEOUT,
    IP_CHANGE_URL,
    ISSUE_BOX_NOT_FOUND,
    ISSUE_LOGIN_REQUIRED,
    PLATFORMS,
    RESCAN_INTERVAL,
    RESCAN_MAX_INTERVAL,
    TITLE_PATTERN,
    entry_title,
)
from .discovery import async_find_boxes, async_networks, async_port_open
from .hub import StredaHub

_LOGGER = logging.getLogger(__name__)

type StredaConfigEntry = ConfigEntry[StredaHub]


@dataclass
class _SearchState:
    """Per config entry, in memory: throttling of the network search and "once per outage" warnings."""

    next_scan: float = 0.0  # time.monotonic() before which no new search runs
    interval: float = RESCAN_INTERVAL
    warned_unreachable: bool = False
    warned_not_found: bool = False
    warned_login: bool = False


def _search_state(hass: HomeAssistant, entry_id: str) -> _SearchState:
    return hass.data.setdefault(DOMAIN, {}).setdefault(entry_id, _SearchState())


def _issue_id(key: str, entry_id: str) -> str:
    return f"{key}_{entry_id}"


def _is_our_box(hub: StredaHub, expected: str | None) -> bool:
    """A broker without a Zigbee coordinator is not a Streda box; with a stored IEEE, it must match."""
    return hub.coordinator_ieee is not None and (expected is None or hub.coordinator_ieee == expected)


async def _async_connect(
    hass: HomeAssistant, entry: ConfigEntry, host: str, port: int, base: str
) -> tuple[StredaHub | None, bool]:
    """Start a hub at host:port. Returns (hub, False) on success, else (None, login_required)."""
    if not await async_port_open(host, port, HOST_CHECK_TIMEOUT):
        _LOGGER.debug("Port %s is closed or not answering at %s", port, host)
        return None, False
    hub = StredaHub(hass, entry.entry_id, host, port, base)
    if await hub.async_start():
        return hub, False
    return None, hub.login_required


@callback
def _login_required(hass: HomeAssistant, entry: ConfigEntry, state: _SearchState, host: str) -> None:
    """The box refuses the connection because it requires a login. Raises ConfigEntryNotReady."""
    if not state.warned_login:
        _LOGGER.warning(
            "The Streda box at %s requires a login (probably added by Isolectra); see Settings > Repairs", host
        )
        state.warned_login = True
    ir.async_create_issue(
        hass,
        DOMAIN,
        _issue_id(ISSUE_LOGIN_REQUIRED, entry.entry_id),
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE_LOGIN_REQUIRED,
        translation_placeholders={"title": entry.title, "host": host},
        learn_more_url=ACCESS_URL,
    )
    raise ConfigEntryNotReady(f"The Streda box at {host} requires a login")


async def _async_search(
    hass: HomeAssistant,
    entry: ConfigEntry,
    state: _SearchState,
    host: str,
    port: int,
    base: str,
    expected: str | None,
) -> StredaHub:
    """Look for the box on the network (throttled). Returns a started hub or raises ConfigEntryNotReady."""
    now = time.monotonic()
    if now < state.next_scan:
        _LOGGER.debug("Skipping network search; next one in %d min", round((state.next_scan - now) / 60))
        raise ConfigEntryNotReady(f"Streda box not reachable at {host}")

    try:
        found = await async_find_boxes(hass, port, base, expected)
    except Exception:  # noqa: BLE001 - treated as "not found"; setup must never crash
        _LOGGER.exception("Searching the network for the Streda box failed")
        found = []

    if len(found) == 1:
        box = found[0]
        hub, login = await _async_connect(hass, entry, box.host, box.port, base)
        if login:
            _login_required(hass, entry, state, box.host)
        if hub is not None and _is_our_box(hub, expected):
            if box.host != host:
                _LOGGER.info("Streda box %s moved from %s to %s", hub.coordinator_ieee, host, box.host)
                hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_HOST: box.host})
            return hub
        if hub is not None:
            await hub.async_stop()
        # Found but not usable right now: retry the address soon, but do not search again at once.
        state.next_scan = now + RESCAN_INTERVAL
        raise ConfigEntryNotReady(f"Streda box found at {box.host}, but it did not answer")

    # Nothing (or, for an entry without a stored IEEE, more than one box) found: wait longer next time.
    state.next_scan = now + state.interval
    state.interval = min(state.interval * 2, RESCAN_MAX_INTERVAL)
    if len(found) > 1:
        _LOGGER.warning(
            "Found %s Streda boxes and cannot tell which one is this entry; use Reconfigure", len(found)
        )
    elif not state.warned_not_found:
        networks = ", ".join(str(net) for net in await async_networks(hass)) or "the local network"
        _LOGGER.warning(
            "Streda box %s not found on %s; see Settings > Repairs", expected or f"from {host}", networks
        )
    state.warned_not_found = True
    ir.async_create_issue(
        hass,
        DOMAIN,
        _issue_id(ISSUE_BOX_NOT_FOUND, entry.entry_id),
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE_BOX_NOT_FOUND,
        translation_placeholders={"title": entry.title, "host": host},
        learn_more_url=IP_CHANGE_URL,
    )
    raise ConfigEntryNotReady(f"Streda box not found at {host} or elsewhere on the network")


@callback
def _async_store_identity(hass: HomeAssistant, entry: ConfigEntry, hub: StredaHub) -> None:
    """Store the coordinator IEEE as identity (entries from before 1.2.0) and fix a generated title."""
    ieee = hub.coordinator_ieee
    if ieee and (entry.data.get(CONF_COORDINATOR_IEEE) != ieee or entry.unique_id != ieee):
        other = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, ieee)
        if other is not None and other.entry_id != entry.entry_id:
            _LOGGER.warning(
                "The Streda box %s is also set up as %s; not storing its identity in %s",
                ieee,
                other.title,
                entry.title,
            )
        else:
            if CONF_COORDINATOR_IEEE not in entry.data:
                _LOGGER.info("Streda box at %s identified as %s", hub.host, ieee)
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_COORDINATOR_IEEE: ieee}, unique_id=ieee
            )
    # The generated title shows the IP address; keep it right. A title the user renamed is kept.
    if (match := TITLE_PATTERN.match(entry.title)) and match["host"] != hub.host:
        hass.config_entries.async_update_entry(entry, title=entry_title(hub.host, len(hub.devices)))


async def async_setup_entry(hass: HomeAssistant, entry: StredaConfigEntry) -> bool:
    data = entry.data
    host: str = data[CONF_HOST]
    port: int = data.get(CONF_PORT, DEFAULT_PORT)
    base: str = data.get(CONF_BASE_TOPIC, DEFAULT_BASE_TOPIC)
    expected: str | None = data.get(CONF_COORDINATOR_IEEE)
    state = _search_state(hass, entry.entry_id)

    hub, login = await _async_connect(hass, entry, host, port, base)
    if login:
        _login_required(hass, entry, state, host)
    if hub is not None and not _is_our_box(hub, expected):
        if hub.coordinator_ieee is None:
            _LOGGER.warning("The broker at %s is not a Streda box (no Zigbee coordinator); searching the network", host)
        else:
            _LOGGER.warning(
                "Another Streda box answers at %s (%s, expected %s); searching the network",
                host,
                hub.coordinator_ieee,
                expected,
            )
        state.warned_unreachable = True
        await hub.async_stop()
        hub = None
    if hub is None:
        if not state.warned_unreachable and time.monotonic() >= state.next_scan:
            _LOGGER.warning("Streda box not reachable at %s; searching the network", host)
            state.warned_unreachable = True
        hub = await _async_search(hass, entry, state, host, port, base, expected)

    # Connected to the right box: clear the outage state and any repair issues.
    hass.data[DOMAIN][entry.entry_id] = _SearchState()
    for key in (ISSUE_BOX_NOT_FOUND, ISSUE_LOGIN_REQUIRED):
        ir.async_delete_issue(hass, DOMAIN, _issue_id(key, entry.entry_id))
    _async_store_identity(hass, entry, hub)

    @callback
    def _reload() -> None:
        hass.config_entries.async_schedule_reload(entry.entry_id)

    hub.on_new_devices = _reload
    hub.on_lost = _reload
    entry.runtime_data = hub
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        await hub.async_stop()
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: StredaConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_stop()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Leave no repair issues or search state behind when the integration is removed."""
    for key in (ISSUE_BOX_NOT_FOUND, ISSUE_LOGIN_REQUIRED):
        ir.async_delete_issue(hass, DOMAIN, _issue_id(key, entry.entry_id))
    hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate entries from older versions. Makes no network call, so it works with the box offline.

    1 (0.1.x) used Home Assistant's MQTT connection: take the box's address from it.
    2.1 (1.0.0-1.1.1) could hold an MQTT login, which the Streda box never needs: remove it.
    The coordinator IEEE is filled in by setup, the first time the box answers.
    """
    if entry.version == 1:
        mqtt_entries = hass.config_entries.async_entries("mqtt")
        if not mqtt_entries or not mqtt_entries[0].data.get("broker"):
            _LOGGER.error(
                "Cannot migrate the Streda entry: no MQTT broker address found. "
                "Remove the Streda integration and add it again with the Streda box's IP address"
            )
            return False
        mqtt = mqtt_entries[0].data
        new_data = {
            CONF_HOST: mqtt["broker"],
            CONF_PORT: mqtt.get("port", DEFAULT_PORT),
            CONF_BASE_TOPIC: entry.data.get(CONF_BASE_TOPIC, DEFAULT_BASE_TOPIC),
        }
        hass.config_entries.async_update_entry(
            entry,
            data=new_data,
            unique_id=f"{new_data[CONF_HOST]}:{new_data[CONF_PORT]}",
            version=2,
            minor_version=2,
        )
        _LOGGER.info("Migrated the Streda entry to its own connection to %s", new_data[CONF_HOST])
        return True

    if entry.version == 2 and entry.minor_version < 2:
        data = dict(entry.data)
        had_login = data.pop(CONF_USERNAME, None) is not None
        had_login = data.pop(CONF_PASSWORD, None) is not None or had_login
        hass.config_entries.async_update_entry(entry, data=data, minor_version=2)
        if had_login:
            _LOGGER.info("Removed the unused MQTT login from the Streda entry")
    return True
