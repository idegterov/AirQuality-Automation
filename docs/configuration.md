# Configuration

Copy `settings.example.json` to an ignored local file named `settings.local.json`. Set home timezone, country, currency, room display names and the actual entity IDs from your own Home Assistant instance. The two logical slots remain room_a and room_b; internal entity IDs stay stable. Sensor domains must be sensor; purifier power, mode and level use switch, select and number. The reference controller expects the literal Home Assistant mode options Manual and Sleep and a numeric fan level range of 1–14. Arbitrary integration-specific mode values are not supported; keep automation disabled until compatibility is verified. Optional filter and purifier PM sensors may be null.

Normal start/stop percentages default to 80 and 46.7 (PM2.5-equivalent 12/7 µg/m³). Room A emergency default 133.3 and Room B 100. Quiet hours 22:00–07:00 are an example, use local time HH:MM; equal boundaries disable quiet hours. Telemetry retention is 1–30 days, subject to a hard storage bound.

Providers default to null. URL formats are in [sensors and data](data-sources.md#outdoor-data). The synthetic RC does not certify live provider access. Do not enable Airly until your agreement permits the local dashboard and telemetry retention and you have completed the attribution obligations described in [third-party notices](../THIRD_PARTY_NOTICES.md). Airly requires an authorized station resource HTTPS URL and API key; weather requires an HTTPS Open-Meteo resource URL for the chosen location. Optional notify entity must be configured locally; otherwise persistent HA notifications are used. Xiaomi Home can be installed separately in HA; map its entities, do not add account details to project files. For optional BLE set the room device address and follow [BLE/MQTT](ble-mqtt.md).

```sh
python3 scripts/configure.py --settings settings.local.json --output runtime
docker compose config --quiet
```

The generator refuses existing output directories. It creates local secrets, HA configuration, dashboard and telemetry settings. Back up the current runtime before switching. Never commit generated files. Validate with the commands in [Contributing](../CONTRIBUTING.md).
