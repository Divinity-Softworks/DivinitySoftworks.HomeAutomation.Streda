# Copyright (c) 2026 Michael K. @ Divinity Softworks
# SPDX-License-Identifier: MIT

"""Constants for the Isolectra Streda integration."""

import re

from homeassistant.const import Platform

DOMAIN = "streda"

CONF_BASE_TOPIC = "base_topic"
# Zigbee IEEE address of the box's own Zigbee radio: identifies the box, whatever its IP address.
CONF_COORDINATOR_IEEE = "coordinator_ieee"
DEFAULT_BASE_TOPIC = "zigbee2mqtt"
DEFAULT_PORT = 1883

PLATFORMS = [Platform.BINARY_SENSOR, Platform.EVENT, Platform.LIGHT, Platform.SENSOR, Platform.SWITCH]

MANUFACTURER = "Isolectra Streda"
STREDA_ZIGBEE_MANUFACTURER = "TKHTechnology"

# Finding the box again after an IP change (seconds).
HOST_CHECK_TIMEOUT = 3  # quick check of the saved address before waiting for the device list
RECONNECT_GRACE = 300  # offline this long at runtime: reload the entry to look for the box
RESCAN_INTERVAL = 600  # wait after a network search that found nothing; doubles ...
RESCAN_MAX_INTERVAL = 3600  # ... up to this during a long outage

# Repair issues (one per config entry: `<key>_<entry_id>`).
ISSUE_BOX_NOT_FOUND = "box_not_found"
ISSUE_LOGIN_REQUIRED = "login_required"
README_URL = "https://github.com/Divinity-Softworks/DivinitySoftworks.HomeAutomation.Streda"
IP_CHANGE_URL = f"{README_URL}#when-the-box-gets-a-new-ip-address"
ACCESS_URL = f"{README_URL}#isolectra-may-close-access"

# Button actions as the box sends them, without the channel suffix: `singleup_l3` -> `singleup`.
EVENT_TYPES = [
    f"{press}{side}"
    for press in ("single", "double", "hold", "release", "long", "longpressed")
    for side in ("", "up", "down")
] + ["other"]

# Wired wall units with their own relays: the relay switches locally when its button is pressed and does
# not report that, so the relay entity follows the button's up/down presses (observed on both models).
FOLLOW_BUTTON = {
    "SN3-1TB5K-03/PW": {"l7": "l5"},
    "SN3-1TB5-03/PW": {"l7": "l5"},
}

# Doorbell push input (observed on the front door unit, SN3-1TB5K).
DOORBELL_INPUT = {"SN3-1TB5K-03/PW": "l8"}

# Mains voltage used to estimate power from the reported current.
MAINS_VOLTAGE = 230

# Title of a config entry as the integration generates it; a title the user renamed does not match.
TITLE_PATTERN = re.compile(r"^Streda box (?P<host>\S+) \((?P<count>\d+) devices\)$")


def entry_title(host: str, count: int) -> str:
    """The generated title of a config entry."""
    return f"Streda box {host} ({count} devices)"


def signal_device(entry_id: str, ieee: str) -> str:
    """Dispatcher signal for state updates of one device."""
    return f"{DOMAIN}_{entry_id}_{ieee}"
