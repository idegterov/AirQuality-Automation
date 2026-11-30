# Quick Start

Requirements: Python 3.11+, Docker with Compose, and a browser. Use a disposable working directory, not an existing Home Assistant installation.

```sh
python3 scripts/demo.py --output runtime
docker compose up -d
```

Open http://127.0.0.1:18123 and complete local HA onboarding with a new test account. Open the Air Quality dashboard. The synthetic sensors and purifier controls are entirely local. Enable the individual room automation, raise indoor PM, and observe purifier state. Lower PM and allow smoothing and minimum run time to elapse. Test the global override, BLE-first controls, synthetic source availability, outdoor PM and CO2. See [operations](operations.md) for detailed acceptance.

Stop the example with `docker compose down`. Retain the runtime only if you need its local test state. To configure real devices, build a **new** runtime, not the synthetic one: see [connect your devices](configuration.md#connect-your-devices). No existing installation is modified.
