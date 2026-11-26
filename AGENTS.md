# Engineering instructions

Keep the system independently installable. Do not commit credentials, device IDs, addresses, station/location data, live household measurements, runtime folders, or private logs. Use generated synthetic fixtures only. Do not connect real hardware or provider accounts in automated tests.

Preserve indoor-first control, independent room gates, manual override, smoothing, minimum runtime/cooldown, hysteresis, sensor freshness, BLE fallback, and asynchronous verification. HA state confirmation is not physical acknowledgment. Keep dependencies minimal and synchronize documentation and tests with changes.

Run the checks in [CONTRIBUTING.md](CONTRIBUTING.md). Use a new isolated runtime and inspect errors before hardware acceptance. Never publish or change licensing without maintainer authorization.
