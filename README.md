# ZTE Mesh for Home Assistant

Local integration for ZTE access points and routers. It shows which devices are connected, which access point they use, and the state of the access points and the router. No cloud. It only reads data, unless you allow controls.

## Features

- **Presence**: a `device_tracker` and an *Access point* sensor for each device you pick, with the band and IP address as attributes.
- **Connected devices**: number and list for the whole network and for each mesh node.
- **Access point**: download and upload rate, wired link speed, uplink state, channel, on/off state, network name (SSID) and BSSID of each band.
- **Router** (`ubus`): mobile network, operator, LTE and 5G signal and bands, internet connection, download and upload rate, data used this month, data limit, unread text messages, firmware update, restart schedule, CPU and memory usage.
- **Controls** (`ubus`, off by default): restart buttons for the router and each access point, a switch for each tracked device that cuts it off the internet, the status lights and the traffic priority. Turn them on under *Configure*.

## Supported devices

The type is detected from the address.

| API | Used by | Tested on |
| --- | --- | --- |
| `panel` | access points with the newer web panel (`/?_type=vpData&_tag=...`) | Z3460, firmware V3.0.0P1, as a mesh agent |
| `ubus` | routers with `zwrt_*` calls under `/ubus/` | MC7523 |

Other models with the same web panel may work but have not been tested. The same goes for an access point that is the main device of the mesh: that mode follows the panel's own code and was only tested with simulated answers.

## Installation

Requires Home Assistant 2026.1 or newer.

[![Open ZTE Mesh in the Marketplace of your Home Assistant](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=bemolxd&repository=ha-zte-mesh&category=integration)

Click the button to open the repository in the **Marketplace** built into Home Assistant (2026.11 or newer), install *ZTE Mesh* and restart Home Assistant.

**Without the button**, or with **HACS**: add `https://github.com/bemolxd/ha-zte-mesh` as a custom repository of type *Integration*, install *ZTE Mesh* and restart.

**Manually**: copy `custom_components/zte_mesh` to `custom_components` in your configuration folder and restart Home Assistant.

Then open *Settings → Devices & services → Add integration → ZTE Mesh* and enter the address and the panel login.

In a mesh, start with the main device. A router with the `ubus` API then reports its access points, and Home Assistant shows them under *Discovered*: you only enter the login of each one. If an access point gets a new IP address, the integration follows it, as long as it was added over HTTPS.

Add the main device as well as the access points. Only the main device knows every client. The access points add their own parameters and the 6 GHz clients, which the router reports as wired.

Devices to track are picked while adding the main device. To change them later, open *Configure* on its entry. Devices that are not connected at the moment are listed there when their name is known.

## Dashboard cards

Two cards come with the integration and need no extra resources. After installing or updating, reload the browser page, then pick them from the card list:

- **ZTE Mesh: router**: signal, transfer, alerts and, when controls are allowed, traffic priority, lights and restart.
- **ZTE Mesh: devices**: devices grouped by access point, with internet switches for the tracked ones.

Both only need the router picked in the card settings.

## Automation example

```yaml
triggers:
  - trigger: state
    entity_id: sensor.my_phone_access_point
    to: Upstairs
actions:
  - action: light.turn_on
    target:
      entity_id: light.upstairs
```

## Good to know

- Data is read every 30 seconds. A device becomes `not_home` 1 minute after it disappears from the lists.
- When the router cannot be reached, trackers become `unavailable`, not `not_home`.
- The panel of an access point allows one user at a time. While you are logged in there, the last data is kept for up to 30 minutes and *Data paused* turns on. Log out when you are done, and polling resumes within 30 seconds. A router that keeps a single session is left alone for 5 minutes after someone logs in to its panel, and then Home Assistant logs in again. When you log in, the panel may ask whether to disconnect the other user: that is Home Assistant, and it is safe to confirm.
- Turn off MAC address rotation for your home Wi-Fi on tracked phones.
- Device names come from the router. When it does not know them, they are looked up in reverse DNS, which works when your DNS server also assigns the addresses (AdGuard Home, Pi-hole, dnsmasq).
- Cutting a device off uses the router's parental control, so the device is added to its list and stays there. Its local network keeps working.
- Only the number of unread text messages is read, never their contents.
- Signal strength per device is only available from an access point that is the main device of the mesh.
- Some devices lock logins after a few wrong passwords. After a rejected password the integration stops polling and asks for a new one.

## Security

- The password is sent only to the device, hashed the way its own panel does it, and never written to logs.
- HTTPS is the default. Plain HTTP is used only if you enter the address with `http://`.
- The devices use self-signed certificates, so the certificate seen during setup is pinned. If it changes, polling stops and Home Assistant asks you to confirm the new one. Some models ship the same certificate on every unit, which makes the pin weaker there.
- Redirects are not followed, and only a fixed list of read requests plus login and logout can be sent. The commands that change something are added only when you allow controls.
- Home Assistant keeps the credentials of all integrations unencrypted in `.storage/core.config_entries`. Protect access to that folder and use encrypted backups.

## Development

Python 3.14 is required.

```bash
pip install -r requirements_test.txt
pytest
```

Changes go to `develop` and reach `main` through a pull request.

## License

[MIT](LICENSE). The license does not cover the ZTE logo.

This project is not affiliated with ZTE. The ZTE logo is a trademark of its owner and is used only to identify the supported devices.
