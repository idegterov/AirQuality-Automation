# Optional BLE / MQTT

The collector supports a Linux Bluetooth adapter and explicitly allowlisted Qingping devices. Install `scripts/requirements-qingping-ble.txt` in a local virtual environment. Review device support with your own sensor before enabling BLE-first mode. Use `python3 scripts/qingping_ble_collector.py --help` for the supported options.

Run the collector continuously on the machine near the monitors, with one `--device` per monitor. Without `--seconds 0` it stops after five minutes.

```sh
# QINGPING_MQTT_USER and QINGPING_MQTT_PASSWORD come from a private environment file
python3 scripts/qingping_ble_collector.py \
  --device <MONITOR_A_ADDRESS> --device <MONITOR_B_ADDRESS> \
  --seconds 0 --publish-mqtt \
  --mqtt-host <BROKER_HOSTNAME> --mqtt-ca-file <CA_FILE>
```

The repository does not include a service unit; use your host's service manager to keep the collector running.

MQTT topics contain the device address, so treat broker logs and captures as private.

Set the matching BLE device address per room in local settings, regenerate the runtime, and configure the HA MQTT integration with an authenticated TLS broker. The generated MQTT sensors subscribe to the collector's default topic prefix. Each room uses stable neutral HA entity IDs. Do not put device identifiers in shared examples. Collector credentials are supplied through QINGPING_MQTT_USER and QINGPING_MQTT_PASSWORD; pass an explicit --device for each authorized device, --publish-mqtt, --mqtt-host, --mqtt-port and --mqtt-ca-file. Use matching certificate hostname verification.

The optional broker example in `transport/mqtt` requires locally generated CA/server certificates and Mosquitto password file in its ignored runtime directory. The supplied ACL separates collector publishing and HA reading. The host port is loopback-only; for container clients configure a private Docker network and TLS certificate name matching their broker hostname. Do not turn off TLS verification or expose the broker to public interfaces.

Validate expiry/fallback by stopping the collector in a disposable environment. Raw diagnostics may contain private measurements; never commit them. Hardware and transport interoperability require local acceptance.

For a synthetic transport smoke test on a disposable Linux Docker host with OpenSSL, install the collector requirements and run `bash tests/run_mqtt_smoke.sh`. The test generates temporary credentials and certificates, decodes a constructed frame, verifies authenticated TLS publication and the generated room subscription mapping, then removes the broker. It does not access BLE hardware or an existing broker.
