# Third-party notices and provider terms

Dependencies are installed separately; their code, container images, credentials, device firmware, provider datasets and proprietary logos are not bundled. Follow the actual version's upstream license and terms.

| Component | Upstream license / terms |
|---|---|
| Home Assistant Core | [Apache-2.0](https://github.com/home-assistant/core/blob/dev/LICENSE.md) |
| Xiaomi Home integration (optional; install separately) | [Xiaomi-specific license](https://github.com/XiaoMi/ha_xiaomi_home/blob/main/LICENSE.md) and [legal notice](https://github.com/XiaoMi/ha_xiaomi_home/blob/main/LegalNotice.md); review account and usage restrictions |
| Qingping device integration | [Qingping developer platform](https://developer.qingping.co/); collector implements device data decoding; no vendor SDK, firmware or provider data is distributed |
| Bleak | [MIT](https://github.com/hbldh/bleak/blob/develop/LICENSE) |
| Paho MQTT Python | [EPL-2.0 or EDL-1.0](https://github.com/eclipse-paho/paho.mqtt.python/blob/master/LICENSE.txt) |
| Eclipse Mosquitto | [EPL-2.0 or EDL-1.0](https://github.com/eclipse-mosquitto/mosquitto/blob/master/LICENSE.txt) |
| PyYAML (tests) | [MIT](https://github.com/yaml/pyyaml/blob/main/LICENSE) |
| Jinja (tests) | [BSD-3-Clause](https://github.com/pallets/jinja/blob/main/LICENSE.txt) |
| Airly (optional) | [Airly API terms](https://airly.org/en/legal/terms-of-service-airly-api/); user supplies an authorized account and selected station; no Airly observations redistributed |
| Open-Meteo (optional) | [Terms and attribution](https://open-meteo.com/en/terms); weather data attribution: Weather data by Open-Meteo.com; review noncommercial free API restrictions |

Additional separately installed test dependencies and screenshot provenance:

- [Home Assistant frontend](https://github.com/home-assistant/frontend/blob/master/LICENSE.md): Apache-2.0. The screenshot shows the project's synthetic dashboard inside the unmodified upstream UI; no affiliation is implied.
- [Playwright Python 1.51.0](https://github.com/microsoft/playwright-python/blob/v1.51.0/LICENSE): Apache-2.0. Browser binaries are obtained from the upstream installation mechanism.
- [GitHub checkout action](https://github.com/actions/checkout/blob/11bd71901bbe5b1630ceea73d27597364c9af683/LICENSE) and [artifact upload action](https://github.com/actions/upload-artifact/blob/ea165f8d65b6e75b540449e92b4886f43607fa02/LICENSE): MIT. These actions run remotely and are not bundled.
- OpenSSL and the Docker tooling are separately installed runtime/test tools, not redistributed here.

Provider restrictions: the optional Xiaomi Home integration and its cloud API are licensed for non-commercial Home Assistant use under Xiaomi's own terms; no integration code, SDK or cloud API implementation is bundled. Airly's published free-plan terms restrict local databases, third-party access and dashboard/application use; do not activate that integration unless an applicable agreement explicitly permits the intended dashboard and retention. Live Airly presentation also requires the authorized logo, platform link, measurement time, source and clear scale. This reference does not bundle the logo or claim live-provider acceptance; complete those obligations locally before enabling it. Open-Meteo free API use is non-commercial and its data require CC BY 4.0 attribution; review the linked terms and use a suitable plan. No provider data is distributed.

The project does not grant rights to third-party services. The synthetic demonstration uses invented data, not provider observations. The project's own code and documentation are licensed under the [MIT License](LICENSE). That license does not extend to the third-party components and services listed above.
