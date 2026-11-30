# Configuration

Copy `settings.example.json` to an ignored local file named `settings.local.json`. Set home timezone, country, currency, room display names and the actual entity IDs from your own Home Assistant instance. The two logical slots remain room_a and room_b; internal entity IDs stay stable. Sensor domains must be sensor; purifier power, mode and level use switch, select and number. The reference controller expects the literal Home Assistant mode options Manual and Sleep and a numeric fan level range of 1–14. Arbitrary integration-specific mode values are not supported; keep automation disabled until compatibility is verified. Optional filter and purifier PM sensors may be null.

Normal start/stop percentages default to 80 and 46.7 (PM2.5-equivalent 12/7 µg/m³). Room A emergency default 133.3 and Room B 100. Quiet hours 22:00–07:00 are an example, use local time HH:MM; equal boundaries disable quiet hours. Telemetry retention is 1–30 days, subject to a hard storage bound.

Providers default to null. URL formats are in [sensors and data](data-sources.md#outdoor-data). The synthetic RC does not certify live provider access. Do not enable Airly until your agreement permits the local dashboard and telemetry retention and you have completed the attribution obligations described in [third-party notices](../THIRD_PARTY_NOTICES.md). Airly requires an authorized station resource HTTPS URL and API key; weather requires an HTTPS Open-Meteo resource URL for the chosen location. Optional notify entity must be configured locally; otherwise persistent HA notifications are used. Xiaomi Home can be installed separately in HA; map its entities, do not add account details to project files. For optional BLE set the room device address and follow [BLE/MQTT](ble-mqtt.md).

```sh
python3 scripts/configure.py --settings settings.local.json --output runtime
docker compose config --quiet
```

The generator refuses existing output directories. It creates local secrets, HA configuration, dashboard and telemetry settings. Back up the current runtime before switching. Never commit generated files. Validate with the commands in [Contributing](../CONTRIBUTING.md).

## Connect your devices

The generated runtime is a Home Assistant instance of its own. It does not merge into an installation you already run, and a new runtime contains no integrations. Entity IDs appear only after the devices are added, so setup takes two passes.

These steps have not been tested end to end. Keep the first runtime until the second one works.

If you ran the demo, stop it with `docker compose down` and move it aside with `mv runtime demo-runtime`.

### 1. Add integrations to a setup runtime

```sh
python3 scripts/configure.py --settings settings.example.json --output runtime
```

For Xiaomi Home, copy its `custom_components/xiaomi_home` folder into `runtime/custom_components/`; see its [installation instructions](https://github.com/XiaoMi/ha_xiaomi_home#installation). Then start Home Assistant:

```sh
docker compose up -d
```

Open http://127.0.0.1:18123, create the account you want to keep and add your integrations, including MQTT if you use the BLE collector. Leave automation off. The example entity IDs do not exist, so the room readings stay unavailable at this stage.

### 2. Collect entity IDs

Find them under Settings → Devices & services → Entities. Copy `settings.example.json` to `settings.local.json` and fill it in.

### 3. Build the real runtime

```sh
docker compose down
mv runtime setup-runtime
python3 scripts/configure.py --settings settings.local.json --output runtime
cp -R setup-runtime/.storage runtime/
cp -R setup-runtime/custom_components runtime/   # skip if the folder does not exist
docker compose up -d
```

`.storage` holds your account, integrations and sign-in tokens, so treat both folders as private. Git ignores them. On Linux the container writes these files as root, and copying them may need `sudo`. Recorder history stays in the old runtime.

After a later change to the settings, repeat this step with another name for the old runtime.

### Xiaomi Home sign-in

Xiaomi Home redirects the browser to `http://homeassistant.local:8123` after sign-in, and its setup offers no other address (checked in version 0.5.0). The example `compose.yaml` does not answer there. One option, not tested here: change the port line to `127.0.0.1:8123:8123` and point `homeassistant.local` to `127.0.0.1` in your computer's hosts file while you sign in.
