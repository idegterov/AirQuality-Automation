# Contributing and testing

Use a separate development checkout and synthetic settings. Changes should be small, tested and documented. Never include captured household data or live device credentials.

From the project directory:

```sh
python3 -m pip install -r scripts/requirements-tests.txt
python3 -m unittest discover -s tests -v
node --check config/www/air-quality-card.js
node --check config/www/room-air-card.js
docker compose config --quiet
docker compose -f transport/mqtt/compose.yaml config --quiet
python3 scripts/configure.py --settings settings.example.json --output runtime-check
docker run --rm --network none -v "$PWD/runtime-check:/config" --entrypoint python3 ghcr.io/home-assistant/home-assistant:2026.9.4 -m homeassistant --script check_config -c /config
```

The hosted product CI also exercises actual Chromium rendering, authenticated TLS MQTT and a clean Quick Start. The timed synthetic HA scenarios (`tests/ha_extended_smoke.py`) are disabled in CI; run them manually when you change controller timing. See the read-only workflow for the exact commands. Use a new output directory for each run. See [Quick Start](docs/quickstart.md) for the synthetic runtime and [operations](docs/operations.md) for hardware acceptance. State explicitly which checks actually ran. A successful configuration check does not prove hardware behavior.
