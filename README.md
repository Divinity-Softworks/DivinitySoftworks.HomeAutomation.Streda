# Isolectra Streda (Unofficial) for Home Assistant

Custom integration that makes the devices of an **Isolectra Streda** installation available in Home Assistant:
lights, relays, dimmers, wall switches, the doorbell and smoke detectors.

The Streda box runs **Zigbee2MQTT** with an MQTT broker on your home network, but has Home Assistant discovery
turned off. This integration reads the box's device list and creates the entities itself, so all devices appear
without any manual configuration.

> **Unofficial.** This project is not affiliated with or supported by Isolectra. A firmware update of the Streda
> box may change its behaviour.
>
> **Use at your own risk.** This integration comes without any warranty (see the [MIT license](LICENSE)). You remain
> responsible for your own installation, including any warranty or service agreement you have with Isolectra.

## Read-only towards the Streda box

The box is the heart of the house's electrical installation, so the integration never changes it:

- it only **subscribes** to the box's MQTT topics;
- the only messages it publishes are **device commands** (`zigbee2mqtt/<device>/set`), and only when you or an
  automation switch an entity;
- it never sends Zigbee2MQTT bridge requests, never publishes retained messages and never changes settings.

## Isolectra may close access

Isolectra changes the Streda box remotely with updates. Since November 2026 they switch off the box's
Zigbee2MQTT dashboard (port `8888`, `frontend.enabled: false`), and at some houses they have also closed the
MQTT connection this integration uses (port `1883`), saying external integrations are not supported.

If that happens to your box:

- the integration shows **Cannot connect** (port closed) or **requires a login** (a login was added; the
  integration cannot log in), and the Streda entities become unavailable. A login shows up as a repair issue
  under **Settings → Repairs**;
- your lights and wall switches keep working as before: Zigbee2MQTT and the broker talk to each other inside
  the box, and the button links are set up by Isolectra;
- automations in Home Assistant that use Streda devices stop.

There is nothing this integration can do about it: only Isolectra can open the connection again. The
alternative is to run your own Zigbee network (your own coordinator with Zigbee2MQTT, which supports Streda
devices since 2026), which means pairing every device again and losing Isolectra's button links.

## What you get

| Streda device | Entities |
|---|---|
| Relays (e.g. ceiling light points `BN1-C`, wired wall units `SN3`) | Switch per relay channel, current (A) and estimated power (W) |
| Dimmer (`SN2-E`) | Dimmable light |
| Wall switches (battery `BN0-S` / `BN0-T`, wired `SN3`) | Button event per press (`singleup`, `singledown`, `doubledown`, ... with `channel` attribute), battery level and battery-low |
| Front door unit (`SN3-1TB5K`) | Doorbell event (`ring`) |
| Smoke detectors (Develco `SMSZB-120`) | Smoke, fault, battery-low, battery level, temperature |
| All devices | Link quality (diagnostic, disabled by default) |

Behaviour worth knowing:

- **Relays are switches.** For a relay that drives a lamp, use *Show as → Light* in the entity settings.
- **Relays on wired wall units follow their own button.** On `SN3` units the relay switches locally when its
  button is pressed without reporting it; the relay entity follows the button presses so its state stays right.
- **Battery levels are remembered across restarts**, because battery devices only report now and then
  (mostly when pressed).
- The box does **not keep device states** on the broker: an entity shows *unknown* until the device reports or
  is switched. The box polls devices regularly, so states fill in by themselves.
- Which wall button controls which light is configured inside the Streda box and is not visible over MQTT.
  Remote-controlled changes that a device does not report (for example switching a dimmer off with a
  double-click on another unit) need a small automation.

## Installation

### Marketplace (recommended, Home Assistant 2026.11 or newer)

The Marketplace is built into Home Assistant and replaces HACS.

1. **Settings → Marketplace.** The first time, accept the warning (until then, nothing can be installed or
   updated) and connect GitHub when asked.
2. Top right: **Add from link**, enter this repository's URL
   (`https://github.com/Divinity-Softworks/DivinitySoftworks.HomeAutomation.Streda`) and select **Add**. If asked
   for a type, choose **Integration**.
3. Open **Isolectra Streda (Unofficial)** and select **Install**. Restart Home Assistant if asked.

New versions appear under **Settings → Updates**.

**Coming from HACS?** After updating Home Assistant to 2026.11, the Marketplace takes over the integration
automatically; only accept the Marketplace warning once, or updates fail.

### HACS (Home Assistant before 2026.11)

1. HACS → ⋮ → **Custom repositories** → add this repository's URL, type **Integration**.
2. Install **Isolectra Streda (Unofficial)** and restart Home Assistant.

### Manual

Copy `custom_components/streda` to `/config/custom_components/streda` and restart Home Assistant.

## Setup

1. **Add the Isolectra Streda (Unofficial) integration** (Settings → Devices & services → Add integration). It first
   searches your network for Streda boxes (up to half a minute) and lists the ones it finds: pick yours.
2. **Not found?** Choose *Enter the IP address myself* (or you get that form directly) and enter the box's
   IP address, port `1883` and base topic `zigbee2mqtt`. There is no username or password: the box has none.
   See [Finding the IP address of the box](#finding-the-ip-address-of-the-box).
3. All devices appear with generic names such as *Streda BN1-C c75a*. Name them and assign rooms in the UI.
   Tip: press a wall switch and watch which relay changes in the logbook to find out which is which.

A fixed IP address for the box in your router (DHCP reservation) is recommended, but not required: see
[When the box gets a new IP address](#when-the-box-gets-a-new-ip-address).

### When the box gets a new IP address

The integration recognises the box by the Zigbee address of its own Zigbee radio (the coordinator), not by
its IP address, and finds it again by itself:

- **At startup**, if the box does not answer at its saved address, the integration searches Home Assistant's
  network the same way as during setup (read-only, at most 1024 addresses, a /22) and continues at the box's
  new address. The title of the entry follows, unless you renamed it.
- **While Home Assistant runs**, if the box stays offline for 5 minutes, the integration reloads and searches.
  A short restart of the box does not trigger a search.
- **DHCP:** where Home Assistant sees the box ask for an address, it updates the address straight away.
- Entities, names, rooms and automations stay as they are.

If the box cannot be found, a repair issue appears under **Settings → Repairs**. The integration keeps
searching by itself: the first time at once, then at most every 10 minutes, later once an hour. The issue
disappears when the box is back. A box on another network (VLAN) than Home Assistant is not found; enter its
address with **Reconfigure**. Reconfigure also takes a replacement box, if Isolectra swaps yours.

### How the search works

The search is read-only, like the rest of the integration. It checks every address of Home Assistant's own
network (at most 1024 addresses, e.g. a /22) for an open MQTT port `1883`. Each address that answers is asked
once for its device list (`zigbee2mqtt/bridge/devices`); only a broker whose list contains Streda devices
(manufacturer `TKHTechnology`) and a Zigbee coordinator is offered. Nothing is published. The search does not
find a box that requires a login, that is on another network (VLAN) than Home Assistant, or when Home
Assistant runs in Docker without host networking; enter the address yourself in those cases.

### Finding the IP address of the box

- **Router:** look in your router's (or mesh app's) list of connected devices. The box has no name there;
  look for a MAC address starting with `00:E6:E8`.
- **Port scan** from a computer on the same network (adjust the range to yours, see `ipconfig` / `ip addr`):

  ```bash
  nmap -p 1883,8888 --open 192.168.68.0/22
  ```

  The box answers on port `1883` (MQTT). Older boxes also answer on `8888`, the Zigbee2MQTT dashboard (change
  things at your own risk); Isolectra switches that off with updates, which does not affect the integration.
- **Confirm** it is the box (read-only):

  ```bash
  docker run --rm eclipse-mosquitto mosquitto_sub -h <ip> -p 1883 -t "zigbee2mqtt/bridge/info" -C 1
  ```

The integration uses **its own connection** to the box. You do not need Home Assistant's MQTT integration,
and an existing MQTT setup (for example your own Mosquitto broker) is not affected.
If the box gets a new IP address that the integration cannot find by itself: Settings → Devices & services →
Isolectra Streda (Unofficial) → ⋮ → **Reconfigure**.

### Upgrading to 1.2.0

Nothing to do: entities, names and automations are kept. The first time the box answers after the update, the
integration stores the box's Zigbee coordinator address, so it can find the box at another IP address later.
The username and password fields are gone (the box has no login); a login stored by an older version is
removed. Do not remove and re-add the integration: that creates new entities.

### Upgrading from 0.1.x

Version 0.1.x used Home Assistant's MQTT integration. On upgrade, the Streda entry takes the box's address
from that MQTT connection automatically; entities and names stay the same. If the MQTT integration was only
used for the Streda box, you can remove it afterwards.

## Languages

English and Dutch.

## Requirements

- Home Assistant 2025.3 or newer (older versions ship an older `paho-mqtt`)
- Network access from Home Assistant to the Streda box (same home network)
- `paho-mqtt` (included with Home Assistant)

## Development

Tested against a Streda box running Zigbee2MQTT 2.6 with the models listed above. Model-specific knowledge
(which relay follows which button, the doorbell input) lives in `custom_components/streda/const.py`.

## License

MIT, see [LICENSE](LICENSE).
