# AirQuality Automation

**Home Assistant starts your air purifiers when the room needs it and stops them when the air is clean again.**

AirQuality Automation is a ready-made Home Assistant setup for two rooms. Each room has its own sensor and purifier. The controller reads PM2.5 and PM10 every two minutes, decides whether that room's purifier should run and at what speed, and shows both rooms, outdoor air and weather on one dashboard. It all runs on your own Home Assistant, with no cloud service in between.

![Synthetic Home Assistant dashboard showing outdoor air and two independent rooms](docs/screenshots/dashboard-synthetic.png)

*Chromium screenshot of the synthetic demo. All readings and names are invented.*

## What it does

- **Runs on indoor readings.** The room index is `max(PM2.5 / 15, PM10 / 45) × 100 %`. A purifier starts at 80 % (12 µg/m³ PM2.5-equivalent) and stops at 46.7 % (7 µg/m³). Readings are smoothed over five minutes, so a short spike does not switch the fan.
- **Treats each room separately.** Room A and Room B have their own gates and emergency thresholds: 133.3 % and 100 % by default. Polluted air in one room never changes the purifier in the other.
- **Avoids on-off cycling.** A 10-minute minimum runtime and cooldown, plus hysteresis between start and stop, keep the purifier steady. Fan speed adapts between levels 1 and 14.
- **Keeps nights quiet.** During quiet hours (22:00–07:00 in the example) a purifier left in Sleep mode stays there unless indoor PM stays high.
- **Leaves you in charge.** A global manual override suppresses every automatic command, and each room's automation can be switched off on its own.
- **Ignores stale data.** If a sensor stops reporting, the controller makes no decisions from old values. With the optional Qingping BLE sensor, it falls back to the room's Xiaomi-compatible Home Assistant sensor.
- **Uses outdoor air as advice.** Airly and Open-Meteo data appear on the dashboard and feed advisories about outdoor pollution, CO2 and open windows (at most one window reminder per two hours). Outdoor data never blocks indoor purification.
- **Keeps telemetry at home.** Measurements are stored locally for 1–30 days (10 by default) under a hard storage limit. Nothing is exported.

## Try it without hardware

You need Python 3.11+, Docker with Compose and a browser.

```sh
python3 scripts/demo.py --output runtime
docker compose up -d
```

Open http://127.0.0.1:18123, create a test account and open the Air Quality dashboard. Raise indoor PM in one room and its purifier starts; lower it, and the purifier stops once smoothing and the minimum runtime have passed. The demo uses synthetic sensors and purifiers in a separate container on localhost, so an existing Home Assistant installation is not touched. Stop it with `docker compose down`.

The full walkthrough is in [Quick Start](docs/quickstart.md).

## Connect your devices

1. Copy `settings.example.json` to `settings.local.json` and set your time zone, room names and the entity IDs from your Home Assistant.
2. Generate a new runtime: `python3 scripts/configure.py --settings settings.local.json --output runtime`.
3. Test manual control with automation off, then enable one room at a time.

| Per room | Entities |
|---|---|
| Sensors | PM2.5, PM10, CO2, temperature and humidity as `sensor` |
| Purifier | power `switch`, mode `select` with `Manual` and `Sleep`, fan level `number` 1–14 |
| Optional | filter and purifier PM sensors; Qingping BLE collector over authenticated TLS MQTT (Linux with Bluetooth); Airly; Open-Meteo; a notify entity |

Before connecting real hardware, read [configuration](docs/configuration.md), [automation logic](docs/automation-logic.md), [BLE/MQTT](docs/ble-mqtt.md) and [operations](docs/operations.md).

## Privacy

Settings, device IDs, credentials, coordinates and telemetry live in local files that git ignores. The repository holds only synthetic examples. External providers and notifications stay off until you enable them. More in [privacy](docs/privacy.md) and [security](SECURITY.md).

## Status and limits

Release candidate `v1.0.0-rc.1`, not yet released. Licensed under the [MIT License](LICENSE).

- It is a two-room reference setup.
- Home Assistant reporting a state change does not prove the purifier responded; check the fan itself.
- PM percentages compare current readings with reference values. They are not WHO exposure averages and make no health claims.
- This is home automation, not a medical or safety-critical system.

## Documentation

[Architecture](docs/architecture.md) · [Automation logic](docs/automation-logic.md) · [Configuration](docs/configuration.md) · [BLE/MQTT](docs/ble-mqtt.md) · [Operations](docs/operations.md) · [Privacy](docs/privacy.md) · [Security](SECURITY.md) · [Contributing and testing](CONTRIBUTING.md) · [Changes](CHANGELOG.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)
