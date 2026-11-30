# Automation logic

## Room index

`max(PM2.5 / 15, PM10 / 45) × 100 %`. The controller uses the raw value and a five-minute time-weighted average. With less than half of that window covered, it uses the raw value.

It runs every two minutes, when a room index crosses its spike threshold and when a room switch is turned on.

```mermaid
flowchart TD
  A["Evaluate a room"] --> B{"Override off and<br/>room switch on?"}
  B -->|No| N["No command"]
  B -->|Yes| C{"Purifier states<br/>readable?"}
  C -->|No| N
  C -->|Yes| D{"Purifier running?"}
  D -->|No| E{"Spike, or 10 min off and<br/>raw and average at start level?"}
  D -->|Yes| F{"10 min on and<br/>raw and average at stop level?"}
  E -->|Yes| On["Turn on, set mode and level"]
  E -->|No| N
  F -->|Yes| Off["Turn off"]
  F -->|No| Adj["Adjust fan level"]
```

## Thresholds

| Rule | Default | Setting |
|---|---|---|
| Start | 80 % (PM2.5 12 or PM10 36 µg/m³) | `control.start_percent` |
| Stop | 46.7 % (PM2.5 7 or PM10 21 µg/m³) | `control.stop_percent` |
| Spike start, Room A | 133.3 % | `rooms.room_a.emergency_start_percent` |
| Spike start, Room B | 100 % | `rooms.room_b.emergency_start_percent` |
| Quiet hours | 22:00–07:00 | `quiet_hours` |

A spike skips the five-minute average and the 10-minute off time. Room A's default is higher so that short spikes from a noisy monitor do not start its purifier.

## Fan level

| Index | Base level |
|---|---|
| below 50 % | 1 |
| 50–70 % | 3 |
| 70–100 % | 4 |
| 100–133.3 % | 6 |
| 133.3 % and above | 10 |

The base level comes from the five-minute average; at 100 % and above the raw value counts if it is higher. A five-minute trend of +10 percentage points adds one level, +20 adds two, and −15 removes one. The result is limited to 10 by day and 5 during quiet hours.

A running purifier moves toward that target in steps. 70 % is the soft escalation point: it changes the step size, not the start or stop thresholds.

| Direction | Condition | Largest step | Wait since the last level change |
|---|---|---|---|
| Up | raw index at 100 % or more | 3 | none |
| Up | level based on 70 % or more, or trend of +20 | 2 | 5 minutes |
| Up | otherwise | 1 | 5 minutes |
| Down | raw and average below 70 %, no rise of 10 or more | 2 | 5 minutes |
| Down | otherwise | 1 | 10 minutes |

The controller checks every two minutes, so a change can come that much later than the wait.

## Quiet hours

A purifier in `Sleep` mode stays in it unless both the raw index and the average are at 100 % or more. A running purifier above level 5 is brought down at once.

## Missing or old data

In the default mode a reading older than 90 minutes is stale. A stopped purifier stays off. A running one is not switched off on stale data, and its level moves toward 3.

## BLE-first mode

An optional switch per room makes BLE the preferred source.

- A BLE reading is valid for 120 seconds, a primary reading for 600 seconds.
- BLE must stay valid for 10 minutes before it takes over; losing it switches to a valid primary source at once.
- If any valid source shows 100 % or more, the higher value wins.
- With no valid source, the index is unavailable.

The entities and logs call the primary source `xiaomi`, whichever integration provides it.

## Command check

After a command the controller waits up to 60 seconds for Home Assistant to report the expected state. If it does not, it logs a warning and sends a notification at most once an hour per room. This checks the integration's state, not the device.

## Alerts

CO2 above 1,000 ppm, likely outdoor pollution coming in through a window and changes in outdoor air quality produce notifications. In BLE-first mode, losing BLE for 10 minutes or every PM source for 3 minutes produces a log warning and a notification. None of these commands a purifier.
