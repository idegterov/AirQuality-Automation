# AirQuality Automation

**Home Assistant starts an air purifier when its room needs it and stops it when the air is clean again.**

This is a two-room Home Assistant setup that grew out of a home installation and is published as a reusable template. Each room has an air quality monitor and a purifier. The controller evaluates PM2.5 and PM10 at least every two minutes and decides for each room whether to run the purifier and how fast. A dashboard shows both rooms next to outdoor air and weather.

![Synthetic Home Assistant dashboard showing outdoor air and two independent rooms](docs/screenshots/dashboard-synthetic.png)

*Screenshot of the synthetic demo. All readings and names are invented.*

## Architecture

```mermaid
flowchart LR
  subgraph room["Each room"]
    M["Air quality monitor<br/>PM2.5, PM10, CO2, T, RH"]
    P["Air purifier"]
  end
  C["Vendor cloud"]
  B["BLE collector<br/>+ TLS MQTT broker"]
  subgraph ha["Home Assistant"]
    S["Source selection<br/>and freshness checks"]
    K["Room controller"]
    D["Dashboard, alerts,<br/>local history"]
  end
  O["Optional: Airly, Open-Meteo"]

  M -- "Wi-Fi" --> C --> S
  M -- "local Wi-Fi" --> S
  M -- "Bluetooth" --> B --> S
  M -- "Bluetooth, HA integration" --> S
  S --> K
  S --> D
  O --> D
  K -- "power, mode, fan level<br/>(via the purifier integration)" --> P
```

The original home installation reads the monitors locally over Bluetooth, falls back to the cloud readings and sends purifier commands through the Xiaomi Home integration. Other setups can use a single path for everything the monitors report. Outdoor data never starts or stops a purifier.

## Hardware

| Part | Reference choice | What it has to provide |
|---|---|---|
| Monitor, one per room | Qingping Air Monitor Lite (CGDN1) | PM2.5, PM10, CO2, temperature, humidity as five `sensor` entities |
| Purifier, one per room | Xiaomi Smart Air Purifier 4 Compact | a power `switch`, a mode `select` with `Manual` and `Sleep`, a fan level `number` 1–14 |
| Host | any machine or VM that runs Home Assistant in Docker | see [where to run it](docs/data-sources.md#where-to-run-home-assistant) |
| Bluetooth, optional | Linux host with a BLE adapter near the monitors | only for the BLE collector |

Other monitors are listed in [sensors and data](docs/data-sources.md).

## Getting data from the devices

| Path | How it works | Strengths | Limits | Status here |
|---|---|---|---|---|
| **Cloud** | Devices report to Xiaomi Cloud, the [Xiaomi Home](https://github.com/XiaoMi/ha_xiaomi_home) integration receives updates from it | Works from any host, including a remote VM | Needs internet and a Xiaomi account; readings can arrive later than over a local path | In use: purifier control and fallback readings |
| **Local Wi-Fi** | Home Assistant talks to devices on the same network | No round trip through a cloud | Support depends on the model and integration | Not tested with this project |
| **Bluetooth** | Monitors broadcast readings, a nearby receiver listens | Local reading, no pairing, no vendor cloud | Short range; sensors only, purifiers still need Wi-Fi or cloud control | In daily use: primary readings, via the included collector |

Integration choices and caveats: [sensors and data](docs/data-sources.md#getting-the-data).

## How the controller decides

The room index is `max(PM2.5 / 15, PM10 / 45) × 100 %`.

- **Start:** the raw index and its five-minute average reach 80 % (12 µg/m³ of PM2.5), after at least 10 minutes off.
- **Stop:** both fall to 46.7 % (7 µg/m³ of PM2.5), after at least 10 minutes on.
- **Spike:** a raw index of 133.3 % in Room A or 100 % in Room B starts the purifier at once. Room A's default is higher so that short spikes from a noisy monitor do not start its purifier. Each room sets its own value.
- **Fan speed:** levels 1–10 by day and 1–5 during quiet hours, changed gradually.
- **Rooms are independent:** each has its own readings, thresholds and on/off switch.
- **You can step in:** a global override stops all automatic commands.

With a room's automation on, the controller also stops a purifier you started by hand once the air is clean. The full rules, including stale data and Sleep mode, are in [automation logic](docs/automation-logic.md).

## Alerts and history

| What you get | When | Needs |
|---|---|---|
| Ventilation reminder | CO2 above 1,000 ppm for five minutes, then hourly while it stays high; switch per room | CO2 reading |
| Outdoor air change | outdoor PM2.5 and its forecast turn bad, or recover | Airly |
| Window check | indirect signs that polluted outdoor air is getting in | Airly |
| Source failure | BLE lost for 10 minutes, or no PM source for 3 minutes | BLE-first mode |
| Command not confirmed | Home Assistant does not report the new purifier state within 60 seconds | — |
| Measurement history | a sample every five minutes in a local database, with CSV export | — |

Alerts appear in Home Assistant unless you set a notify entity. None of them commands a purifier.

## Try it without hardware

You need Python 3.11+, Docker with Compose and a browser.

```sh
git clone https://github.com/idegterov/AirQuality-Automation.git
cd AirQuality-Automation
python3 scripts/demo.py --output runtime
docker compose up -d
```

Open http://127.0.0.1:18123, create a test account and open the Air Quality dashboard. Turn on a room's automation and raise its indoor PM: the purifier starts. Lower PM and it stops after the average has dropped and the minimum runtime has passed. All devices are simulated. Stop the demo with `docker compose down`. Full walkthrough: [Quick Start](docs/quickstart.md).

## Use it with your devices

The generator builds a separate Home Assistant configuration and does not merge into one you already run. Add your devices to that instance. Their entity IDs are known only after that, so setup takes two passes:

1. Build a runtime from the example settings, start it and add your device integrations.
2. Copy `settings.example.json` to `settings.local.json`. Set the time zone, room names and the entity IDs you now see.
3. Build a new runtime from your settings and carry your account and integrations over to it.
4. Test manual control with automation off, then enable one room at a time.

Commands: [connect your devices](docs/configuration.md#connect-your-devices). This path has not been tested end to end; keep the first runtime until the second one works.

`compose.yaml` is an isolated example. Adapt it for a permanent installation:

- it listens on `127.0.0.1:18123` only and does not restart after a reboot;
- it has no host network and no access to the host's Bluetooth, so do not expect local discovery or Home Assistant's Bluetooth integrations to work;
- Xiaomi Home sign-in needs a different address, see [connect your devices](docs/configuration.md#xiaomi-home-sign-in).

All settings are described in [configuration](docs/configuration.md).

## Project layout

| Path | Contents |
|---|---|
| `config/` | Home Assistant template: sensors, controller automations, dashboard cards |
| `settings.example.json` | the settings file you copy and edit |
| `scripts/configure.py` | builds a local `runtime/` from the template and your settings |
| `scripts/demo.py` | builds a runtime with simulated devices |
| `scripts/qingping_ble_collector.py` | optional BLE reader that publishes to MQTT |
| `scripts/air-telemetry.py` | local measurement history |
| `transport/mqtt/` | example TLS Mosquitto broker with access rules |
| `tests/` | controller, generator and runtime tests |
| `docs/` | documentation |

## Privacy

The repository is meant to hold only placeholders and synthetic data. Your entity IDs, Bluetooth addresses, API keys and station and location URLs go into `settings.local.json` and `runtime/`, which git ignores. Measurement history stays on the host for 1–30 days (10 by default). If you use the cloud path, the device vendor receives your readings. Outdoor providers and notifications are off until you configure them. More: [privacy](docs/privacy.md), [security](SECURITY.md).

## Status and limits

Release candidate `v1.0.0-rc.1`, not yet released.

- It is a two-room reference setup.
- The controller expects the entity shapes listed under [Hardware](#hardware). Other models need testing and may need changes.
- A state change in Home Assistant does not prove the purifier responded; check the fan.
- PM percentages compare current readings with reference values. They are not WHO exposure averages and make no health claims.
- This is home automation, not a medical or safety-critical system.

## Documentation

[Sensors and data](docs/data-sources.md) · [Architecture](docs/architecture.md) · [Automation logic](docs/automation-logic.md) · [Configuration](docs/configuration.md) · [BLE/MQTT](docs/ble-mqtt.md) · [Operations](docs/operations.md) · [Privacy](docs/privacy.md) · [Security](SECURITY.md) · [Contributing and testing](CONTRIBUTING.md) · [Changes](CHANGELOG.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)

Licensed under the [MIT License](LICENSE).
