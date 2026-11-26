# Architecture

```mermaid
flowchart LR
  Indoor[Indoor HA sensors] --> Select[Freshness and source selection]
  BLE[Optional BLE collector] --> MQTT[Authenticated TLS MQTT]
  MQTT --> Select
  Select --> Control[Independent room controllers]
  Override[Manual override and room gates] --> Control
  Control --> HA[HA switch select and number]
  HA --> Verify[Asynchronous HA state verification]
  Select --> Cards[Dashboard cards]
  Outdoor[Optional outdoor and weather] --> Cards
  Outdoor --> Advisory[Advisories]
  Select --> Advisory
  Select --> Telemetry[Bounded local telemetry]
```

The default installation is local. Home Assistant manages entity integrations, template sensors, automations, dashboard and persistent notifications. The optional BLE collector runs separately on a host with Bluetooth. Outdoor providers supply context and advisories, not an activation prerequisite. Cloud telemetry is deliberately excluded. No medical or physical hardware acknowledgment claims are made.
