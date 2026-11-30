# Privacy

Keep all runtime configuration, account data, provider station URLs, coordinates, device identifiers, notification recipients, TLS credentials, telemetry and diagnostic files local and out of version control. The default synthetic settings contain no real household data. Generated secrets and telemetry settings are private files.

The cloud path sends device readings to the device vendor. Bluetooth addresses appear in `settings.local.json`, in `runtime/mqtt.yaml`, in MQTT topics and in collector data. Keep the output directory named `runtime`: other names are not necessarily ignored by git.

The local sampler retains bounded measurements; change retention in settings and inspect local storage regularly. Cloud export is excluded. Optional external providers and notification integrations send requests under their own privacy policies; enable only with informed consent. BLE/MQTT is opt-in. Avoid exposing the dashboard/broker outside your controlled network. Before sharing screenshots, remove any real household content and inspect image metadata.
