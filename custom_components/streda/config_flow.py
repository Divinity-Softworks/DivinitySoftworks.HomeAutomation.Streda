# Copyright (c) 2026 Michael K. @ Divinity Softworks
# SPDX-License-Identifier: MIT

"""Config flow for Isolectra Streda: connect directly to the Streda box's MQTT broker.

Setup starts with a read-only search of the local network; the user picks a box that was found or
enters the address by hand. A box is identified by the IEEE address of its Zigbee coordinator, so the
same box is recognised at any IP address (also through DHCP discovery).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from .client import (
    ERROR_NO_DEVICE_LIST,
    coordinator_ieee,
    count_devices,
    has_streda_devices,
    read_device_list,
)
from .const import (
    CONF_BASE_TOPIC,
    CONF_COORDINATOR_IEEE,
    DEFAULT_BASE_TOPIC,
    DEFAULT_PORT,
    DOMAIN,
    entry_title,
)
from .discovery import FoundBox, async_find_boxes, read_streda_box

_LOGGER = logging.getLogger(__name__)

# Choice in the list of found boxes to enter the address by hand instead.
MANUAL = "manual"
FIND_IP_URL = "https://github.com/Divinity-Softworks/DivinitySoftworks.HomeAutomation.Streda#finding-the-ip-address-of-the-box"
ERROR_NOT_STREDA_BOX = "not_streda_box"


def _schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
            vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=65535)
            ),
            vol.Required(
                CONF_BASE_TOPIC, default=defaults.get(CONF_BASE_TOPIC, DEFAULT_BASE_TOPIC)
            ): str,
        }
    )


def _entry_data(host: str, port: int, base: str, ieee: str) -> dict[str, Any]:
    return {CONF_HOST: host, CONF_PORT: port, CONF_BASE_TOPIC: base, CONF_COORDINATOR_IEEE: ieee}


class StredaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up the connection to a Streda box."""

    VERSION = 2
    # 2.2 (1.2.0): coordinator IEEE as identity, no MQTT login. A minor bump keeps a downgrade working.
    MINOR_VERSION = 2

    def __init__(self) -> None:
        self._scan: asyncio.Task[list[FoundBox]] | None = None
        self._found: list[FoundBox] = []
        self._discovered: FoundBox | None = None

    async def _validate(self, user_input: dict[str, Any]) -> tuple[FoundBox | None, str, str | None]:
        """Read the box at the entered address. Returns (box, base topic, error key)."""
        host = user_input[CONF_HOST].strip()
        port = user_input[CONF_PORT]
        base = user_input[CONF_BASE_TOPIC].strip().strip("/")
        devices, error = await self.hass.async_add_executor_job(read_device_list, host, port, base)
        if devices is None:
            return None, base, error or ERROR_NO_DEVICE_LIST
        ieee = coordinator_ieee(devices)
        if ieee is None or not has_streda_devices(devices):
            return None, base, ERROR_NOT_STREDA_BOX
        return FoundBox(host, port, count_devices(devices), ieee), base, None

    def _configured_ids(self) -> set[str | None]:
        return {entry.unique_id for entry in self._async_current_entries(include_ignore=False)}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Search the network for Streda boxes first."""
        if self._scan is None:
            self._scan = self.hass.async_create_task(async_find_boxes(self.hass))
        if not self._scan.done():
            return self.async_show_progress(step_id="user", progress_action="scan", progress_task=self._scan)

        try:
            found = self._scan.result()
        except Exception:  # noqa: BLE001 - the search is a convenience; entering the address still works
            _LOGGER.exception("Searching the network for Streda boxes failed")
            found = []
        # Entries from before 1.2.0 still have `host:port` as unique ID until their box has answered once.
        configured = self._configured_ids()
        self._found = [
            box
            for box in found
            if box.coordinator_ieee not in configured and f"{box.host}:{box.port}" not in configured
        ]
        if len(self._found) < len(found):
            _LOGGER.debug("Not offering boxes that are already set up: %s", configured)
        return self.async_show_progress_done(next_step_id="pick" if self._found else "manual")

    async def async_step_pick(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose one of the boxes that were found, or enter the address by hand."""
        if user_input is not None:
            box = next((box for box in self._found if box.host == user_input[CONF_HOST]), None)
            if box is None:
                return await self.async_step_manual()
            await self.async_set_unique_id(box.coordinator_ieee)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=entry_title(box.host, box.devices),
                data=_entry_data(box.host, box.port, DEFAULT_BASE_TOPIC, box.coordinator_ieee),
            )

        options = [
            SelectOptionDict(value=box.host, label=f"{box.host} ({box.devices} devices)") for box in self._found
        ]
        options.append(SelectOptionDict(value=MANUAL, label=MANUAL))
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=self._found[0].host): SelectSelector(
                    SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST, translation_key="box")
                )
            }
        )
        return self.async_show_form(
            step_id="pick", data_schema=schema, description_placeholders={"count": str(len(self._found))}
        )

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Enter the address of the box by hand."""
        errors: dict[str, str] = {}
        # Coming from the list of found boxes, user_input holds only the choice, not this form.
        if user_input is not None and CONF_PORT in user_input:
            box, base, error = await self._validate(user_input)
            if box is None:
                errors["base"] = error or ERROR_NO_DEVICE_LIST
            else:
                await self.async_set_unique_id(box.coordinator_ieee)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=entry_title(box.host, box.devices),
                    data=_entry_data(box.host, box.port, base, box.coordinator_ieee),
                )
        else:
            user_input = None

        return self.async_show_form(
            step_id="manual",
            data_schema=_schema(user_input or {}),
            errors=errors,
            description_placeholders={"find_ip_url": FIND_IP_URL},
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the address, e.g. when the Streda box got a new IP address or was replaced.

        A different box is accepted on purpose (for example after Isolectra replaced it): the user chose
        this address. Only a box that belongs to another entry is refused.
        """
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            box, base, error = await self._validate(user_input)
            if box is None:
                errors["base"] = error or ERROR_NO_DEVICE_LIST
            else:
                other = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, box.coordinator_ieee)
                if other is not None and other.entry_id != entry.entry_id:
                    return self.async_abort(reason="already_configured")
                previous = entry.data.get(CONF_COORDINATOR_IEEE)
                if previous and previous != box.coordinator_ieee:
                    _LOGGER.info("Streda entry now uses the box %s (was %s)", box.coordinator_ieee, previous)
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=box.coordinator_ieee,
                    data=_entry_data(box.host, box.port, base, box.coordinator_ieee),
                )

        return self.async_show_form(
            step_id="reconfigure", data_schema=_schema(user_input or dict(entry.data)), errors=errors
        )

    async def async_step_dhcp(self, discovery_info: DhcpServiceInfo) -> ConfigFlowResult:
        """A device with the Streda box's MAC prefix appeared on the network (or renewed its lease)."""
        ip = discovery_info.ip
        # Lease renewals of a box at its known address (also one the user chose to ignore): stop here,
        # without connecting to the box.
        if any(entry.data.get(CONF_HOST) == ip for entry in self._async_current_entries(include_ignore=True)):
            _LOGGER.debug("DHCP: Streda box at %s is already set up", ip)
            return self.async_abort(reason="already_configured")

        box = await self.hass.async_add_executor_job(read_streda_box, ip, DEFAULT_PORT, DEFAULT_BASE_TOPIC)
        if box is None:
            return self.async_abort(reason="not_streda_device")

        await self.async_set_unique_id(box.coordinator_ieee)
        known = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, box.coordinator_ieee)
        if known is not None and known.data.get(CONF_HOST) != ip:
            _LOGGER.info("Streda box %s moved from %s to %s", box.coordinator_ieee, known.data.get(CONF_HOST), ip)
        self._abort_if_unique_id_configured(updates={CONF_HOST: ip})

        # An entry from before 1.2.0 may be this box, but cannot be matched until it has answered once.
        entries = self._async_current_entries(include_ignore=False)
        if any(CONF_COORDINATOR_IEEE not in entry.data for entry in entries):
            return self.async_abort(reason="not_ready")

        self._discovered = box
        self.context["title_placeholders"] = {"host": ip}
        return await self.async_step_dhcp_confirm()

    async def async_step_dhcp_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Confirm setting up a Streda box that was discovered through DHCP."""
        box = self._discovered
        assert box is not None
        if user_input is not None:
            return self.async_create_entry(
                title=entry_title(box.host, box.devices),
                data=_entry_data(box.host, box.port, DEFAULT_BASE_TOPIC, box.coordinator_ieee),
            )
        self._set_confirm_only()
        return self.async_show_form(
            step_id="dhcp_confirm",
            description_placeholders={"host": box.host, "count": str(box.devices)},
        )
