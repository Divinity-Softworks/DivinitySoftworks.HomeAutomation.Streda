# Copyright (c) 2026 Michael K. @ Divinity Softworks
# SPDX-License-Identifier: MIT

"""Find Streda boxes on the local network, read-only.

Two passes: a quick TCP check for the MQTT port on every address of Home Assistant's own networks, then,
for each address that answers, one read of the retained device list. Only a broker whose device list
contains Streda devices and a Zigbee coordinator counts as a Streda box, so another MQTT broker on the
network is never offered. Nothing is published and nothing is changed on any device.

The same search finds a configured box again after it got a new IP address: the box is recognised by the
IEEE address of its Zigbee coordinator, which does not change with the IP.
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network, ip_interface
import logging

from homeassistant.components import network
from homeassistant.core import HomeAssistant

from .client import coordinator_ieee as find_coordinator_ieee, count_devices, has_streda_devices, read_device_list
from .const import DEFAULT_BASE_TOPIC, DEFAULT_PORT

_LOGGER = logging.getLogger(__name__)

# Scan at most 1024 addresses per network. Mesh routers such as TP-Link Deco hand out a /22
# (192.168.68.0 - 192.168.71.255); bigger networks are narrowed to the /22 around Home Assistant.
MAX_PREFIX = 22
CONNECT_TIMEOUT = 1.0
CONCURRENCY = 128
CONFIRM_TIMEOUT = 5


@dataclass(frozen=True)
class FoundBox:
    """A Streda box that answered on the network."""

    host: str
    port: int
    devices: int
    coordinator_ieee: str


async def async_networks(hass: HomeAssistant) -> list[IPv4Network]:
    """The private IPv4 networks of Home Assistant's enabled network adapters."""
    networks: set[IPv4Network] = set()
    for adapter in await network.async_get_adapters(hass):
        if not adapter["enabled"]:
            continue
        for ip in adapter["ipv4"]:
            iface = ip_interface(f"{ip['address']}/{ip['network_prefix']}")
            if not iface.ip.is_private or iface.ip.is_loopback or iface.ip.is_link_local:
                continue
            net = iface.network
            if net.prefixlen < MAX_PREFIX:
                net = ip_interface(f"{iface.ip}/{MAX_PREFIX}").network
            networks.add(net)
    return sorted(networks)


async def async_port_open(host: str, port: int, timeout: float = CONNECT_TIMEOUT) -> bool:
    """Whether a TCP connection to host:port succeeds within the timeout. Sends nothing."""
    try:
        _reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, TimeoutError):
        return False
    writer.close()
    with suppress(OSError):
        await writer.wait_closed()
    return True


async def _port_open_limited(host: str, port: int, limit: asyncio.Semaphore) -> bool:
    async with limit:
        return await async_port_open(host, port)


def read_streda_box(host: str, port: int, base: str, timeout: float = CONFIRM_TIMEOUT) -> FoundBox | None:
    """The Streda box at host:port, or None if the broker there is not one (blocking; run in an executor)."""
    devices, _error = read_device_list(host, port, base, timeout)
    if not devices or not has_streda_devices(devices):
        return None
    ieee = find_coordinator_ieee(devices)
    if ieee is None:
        return None
    return FoundBox(host, port, count_devices(devices), ieee)


async def async_find_boxes(
    hass: HomeAssistant,
    port: int = DEFAULT_PORT,
    base: str = DEFAULT_BASE_TOPIC,
    coordinator_ieee: str | None = None,
) -> list[FoundBox]:
    """Scan Home Assistant's own networks for Streda boxes that don't require a login.

    With `coordinator_ieee`, only the box with that Zigbee coordinator is returned.
    """
    hosts = [str(host) for net in await async_networks(hass) for host in net.hosts()]
    _LOGGER.debug("Looking for Streda boxes on port %s of %s addresses", port, len(hosts))

    limit = asyncio.Semaphore(CONCURRENCY)
    answers = await asyncio.gather(*(_port_open_limited(host, port, limit) for host in hosts))
    candidates = [host for host, is_open in zip(hosts, answers, strict=True) if is_open]
    _LOGGER.debug("Port %s is open on %s", port, candidates)

    results = await asyncio.gather(
        *(hass.async_add_executor_job(read_streda_box, host, port, base) for host in candidates)
    )
    boxes = [box for box in results if box is not None]
    if coordinator_ieee is not None:
        boxes = [box for box in boxes if box.coordinator_ieee == coordinator_ieee]
    _LOGGER.debug("Streda boxes found: %s", boxes)
    return sorted(boxes, key=lambda box: IPv4Address(box.host))
