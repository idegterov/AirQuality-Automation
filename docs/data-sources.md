# Sensors and data

## Monitors

The project needs five readings per room: PM2.5, PM10, CO2, temperature and relative humidity.

| Monitor | Ways into Home Assistant | Notes |
|---|---|---|
| Qingping Air Monitor Lite (CGDN1) | Xiaomi Home (cloud); [Qingping integration](https://www.home-assistant.io/integrations/qingping/) (Bluetooth); the collector in this repository (Bluetooth) | Reference device |
| [AirGradient](https://www.home-assistant.io/integrations/airgradient/) indoor monitors | AirGradient integration, local Wi-Fi | Open hardware and firmware. Not tested with this project |
| [Apollo AIR-1](https://github.com/ApolloAutomation/AIR-1) | ESPHome, local Wi-Fi | Order the variant with the CO2 sensor. Not tested with this project |

Another monitor can fit if Home Assistant exposes all five readings as `sensor` entities with PM in µg/m³ and CO2 in ppm.

## Purifiers

The reference device is the Xiaomi Smart Air Purifier 4 Compact.

| Entity | Domain | Requirement |
|---|---|---|
| Power | `switch` | on / off |
| Mode | `select` | options named exactly `Manual` and `Sleep` |
| Fan level | `number` | 1–14 |
| Filter life, optional | `sensor` | shown on the dashboard |
| Built-in PM2.5, optional | `sensor` | stored in local history |

A purifier exposed as a `fan` entity, or with other mode names, does not work without changes to the automations.

## What is collected

| Data | Source | Used for | Starts or stops a purifier |
|---|---|---|---|
| Indoor PM2.5, PM10 | room monitor | room index, dashboard, advisories | Yes |
| Indoor CO2 | room monitor | ventilation and window reminders | No |
| Temperature, humidity | room monitor | dashboard, history | No |
| Purifier power, mode, level | purifier | control, command check, history | State feedback |
| Outdoor PM1, PM2.5, PM10, index, forecast | Airly, optional | dashboard, outdoor and window alerts | No |
| Wind and temperature | Open-Meteo, optional | dashboard | No |

## Getting the data

The generator only needs entity IDs, so the transport is whatever your Home Assistant integration uses.

### Cloud

[Xiaomi Home](https://github.com/XiaoMi/ha_xiaomi_home), Xiaomi's integration, signs in to your Xiaomi account. Monitors and purifiers send data to Xiaomi Cloud, and the integration subscribes to updates there. It is installed separately.

The original installation uses it for purifier commands and as the fallback for monitor readings. It works wherever Home Assistant runs. It depends on your internet connection and the vendor's service, and updates can arrive with more delay than over a local path. This project has no latency measurements for any path.

### Local Wi-Fi

Home Assistant has to reach the devices on your network. For Xiaomi devices the options differ:

- Xiaomi Home has a LAN control option. Its [FAQ](https://github.com/XiaoMi/ha_xiaomi_home#faq) recommends not using it. Its other local mode needs a Xiaomi hub that is sold only in mainland China.
- The built-in [Xiaomi Miio](https://www.home-assistant.io/integrations/xiaomi_miio/) integration lists the Air Purifier 4 and 4 Pro, not the 4 Compact.
- The community integration [Xiaomi Miot Auto](https://github.com/al-one/hass-xiaomi-miot) has a local mode. Its entity types and names can differ from the reference ones.

None of these has been tested with this project. Check the mode names and the fan level range before enabling automation. AirGradient and ESPHome monitors work locally.

### Bluetooth

The Qingping Air Monitor Lite broadcasts its readings over Bluetooth Low Energy. There are two ways to receive them:

1. **Home Assistant's Qingping integration.** Needs a Bluetooth adapter on the host or an ESPHome Bluetooth proxy. It provides all five readings, so these entities can serve as the primary source.
2. **The collector in this repository.** Runs on a Linux machine near the monitors and publishes to an authenticated TLS MQTT broker, so Home Assistant can be elsewhere. It supplies PM2.5, PM10 and CO2 on top of the primary source, which stays as the fallback. Setup: [BLE/MQTT](ble-mqtt.md).

The original installation uses the collector as its primary source. It is switched on per room with [BLE-first mode](automation-logic.md#ble-first-mode), which is off in a new runtime.

Purifiers are not controlled over Bluetooth here.

## Where to run Home Assistant

| Host | Cloud | Local Wi-Fi | Bluetooth |
|---|---|---|---|
| Mini PC or single-board computer at home | Yes | Yes | With an adapter or proxy |
| Any virtual machine outside the home | Yes | Only through a VPN or routed network; some devices answer only on their own subnet | Collector at home, with a private network to the broker |

Do not expose the dashboard or the MQTT broker to the public internet.

## Outdoor data

Both providers are optional. Set them in `settings.local.json` with your own station and location.

```json
"providers": {
  "airly": {
    "url": "https://airapi.airly.eu/v2/measurements/installation?installationId=<STATION_ID>",
    "api_key": "<YOUR_API_KEY>"
  },
  "weather": {
    "url": "https://api.open-meteo.com/v1/forecast?latitude=<LAT>&longitude=<LON>&current=wind_speed_10m,temperature_2m&hourly=wind_speed_10m,temperature_2m&wind_speed_unit=ms&forecast_hours=12"
  }
}
```

Keep `wind_speed_unit=ms` and leave the time zone parameter out: the card expects metres per second and UTC timestamps.

Airly is polled every 20 minutes (72 requests a day) and Open-Meteo every 15. Both have usage terms; Airly's free plan restricts dashboard use and local storage. Read [third-party notices](../THIRD_PARTY_NOTICES.md) before enabling either.

The outdoor card and outdoor alerts are written for Airly's response format. Another provider needs changes to the template and the card.
