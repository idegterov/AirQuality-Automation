# Operations, troubleshooting and acceptance

**Backup and rollback:** stop the isolated Compose project, securely copy its runtime and local settings, and record the image version. Generate a new runtime in a different directory; validate before switching. To roll back, restore the previous runtime and image. Do not overwrite or delete the only backup.

**Synthetic acceptance:** follow [Quick Start](quickstart.md). Raise room A indoor PM above emergency start; verify the enabled room changes state without changing room B. Lower PM and wait for minimum runtime, cooldown and smoothed readings. Toggle manual override and verify new commands are suppressed. Test quiet-hour start/end and emergency handling. Change outdoor PM and CO2; verify advisories independently of purifier actions. Disable each synthetic source, check fallback, then restore it. Review logs for configuration errors and unexpected actions. HA state checks verify integration state, not the physical device.

**Before real hardware:** confirm entity IDs and supported purifier modes/speeds, calibrate sensor readings against manufacturer guidance, test manual control first with automation disabled, then enable one room at a time under supervision. Verify actual fan behavior independently of HA state, and disable automation immediately if unexpected behavior occurs.

**Troubleshooting:** inspect HA logs, sensor availability, entity IDs and room gates. Check MQTT TLS hostname, CA, credentials, topic prefix and expiry. Check provider terms, station URL and API key only locally. Use manual override when diagnosing. Review telemetry retention and available disk space.

Limitations: two-room reference installation; no physical hardware certification, clinical claims, or cloud telemetry export. Provider and hardware behavior depend on local integrations and credentials.
