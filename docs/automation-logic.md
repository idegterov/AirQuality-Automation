# Automation logic

The indoor PM reference index uses current PM2.5 and PM10 against their reference concentrations. Five-minute smoothing, freshness validation, independent room gates, minimum runtime and cooldown, hysteresis, emergency thresholds and adaptive speed logic prevent unnecessary switching. The default START/STOP PM2.5-equivalent values are 12/7 µg/m³. Quiet hours limit normal behavior; emergency handling follows the controller code. The optional outdoor measurements do not gate indoor start.

```mermaid
flowchart TD
  A[New indoor reading or periodic evaluation] --> B{Override or room disabled?}
  B -->|Yes| C[No automatic command]
  B -->|No| D{Fresh indoor source?}
  D -->|No| E[Suppress decisions from stale inputs]
  D -->|Yes| F[Evaluate emergency and smoothed PM]
  F --> G[Apply thresholds runtime cooldown and quiet-hour rules]
  G --> H[Select permitted purifier action]
  H --> I[Verify HA state asynchronously]
```

BLE-first selection is optional; stale or unavailable BLE values fall back to valid Xiaomi-compatible HA sensors. CO2, outdoor pollution and window-risk advisory paths remain separate. HA state confirmation is not actual hardware acknowledgment. Instantaneous reference percentages are not WHO-defined exposure averages.
