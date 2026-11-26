# AirQuality Automation

**Intelligent air quality monitoring and adaptive purification for healthier indoor environments.**

A two-room Home Assistant reference system combining indoor sensors, optional outdoor air quality and weather, independent adaptive purifier control, and bounded local telemetry.

- Indoor-first PM control with hysteresis, smoothing, emergency thresholds and manual override.
- Optional Qingping BLE/MQTT data source, Xiaomi-compatible Home Assistant entity mappings, Airly and weather.
- Local dashboard and notification defaults; no private cloud telemetry service required.

## Synthetic dashboard

![Synthetic Home Assistant dashboard showing outdoor air and two independent rooms](docs/screenshots/dashboard-synthetic.png)

Actual Chromium screenshot of the disposable synthetic demo; all readings and identifiers are invented. No live provider or household data.

## Getting started

Start with the [synthetic demonstration](docs/quickstart.md), which does not require hardware or provider credentials. Then review [configuration](docs/configuration.md), [automation logic](docs/automation-logic.md), [BLE/MQTT](docs/ble-mqtt.md) and [operations](docs/operations.md) before connecting devices.

## Documentation

[Architecture](docs/architecture.md) · [Privacy](docs/privacy.md) · [Security](SECURITY.md) · [Contributing and testing](CONTRIBUTING.md) · [Changes](CHANGELOG.md) · [Third-party notices](THIRD_PARTY_NOTICES.md).

The displayed PM percentages compare instantaneous concentrations with reference values; they do not establish compliance with WHO exposure averages or guarantee health outcomes. Hardware compatibility and physical response require local acceptance.

License selection is pending; no project license has been granted by this document.
