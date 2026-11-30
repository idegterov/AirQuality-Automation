# Architecture

## Build time

```mermaid
flowchart LR
  T["config/ template<br/>placeholder entity IDs"] --> G["scripts/configure.py"]
  S["settings.local.json<br/>your entity IDs and options"] --> G
  G --> R["runtime/<br/>Home Assistant configuration,<br/>dashboard, secrets"]
  R --> HA["Home Assistant"]
```

The template uses placeholder entity IDs. The generator validates your settings, replaces the placeholders and writes a new directory. It refuses to overwrite an existing one. To change a setting, generate a new runtime.

## Run time

```mermaid
flowchart LR
  Primary["Primary sensor entities<br/>cloud, Wi-Fi or Bluetooth integration"] --> Select["Source selection<br/>and freshness"]
  BLE["Optional BLE collector"] --> MQTT["Authenticated TLS MQTT"] --> Select
  Select --> Index["Room PM index<br/>and 5-minute average"]
  Index --> Control["Room controller"]
  Gates["Global override,<br/>room switches"] --> Control
  Control --> Purifier["switch, select, number"]
  Purifier --> Verify["State check after command"]
  Select --> Advice["CO2, window and sensor health alerts"]
  Outdoor["Optional outdoor providers"] --> Advice
  Select --> Cards["Dashboard"]
  Outdoor --> Cards
  Select --> History["Local history, every 5 minutes"]
```

| Component | Runs in | Source |
|---|---|---|
| Source selection, index, averages | Home Assistant | `config/configuration.yaml` |
| Controller, command check, alerts | Home Assistant | `config/automations.yaml` |
| Dashboard cards | browser | `config/www/` |
| Local history | Home Assistant, as a shell command | `scripts/air-telemetry.py` |
| BLE collector | Linux host near the monitors | `scripts/qingping_ble_collector.py` |
| MQTT broker | a host both sides can reach privately | `transport/mqtt/` |

## Boundaries

- Rooms share the global override; readings, switches and commands are per room.
- Outdoor providers inform the dashboard and alerts. They are not needed to start purification.
- The project's own history stays on the host. Integrations you add, such as a vendor cloud, follow their own policies.
- Notifications are local Home Assistant notifications unless you set a `notify` entity.
- The controller sees only what Home Assistant reports about a purifier. It cannot confirm that the fan physically moved.
