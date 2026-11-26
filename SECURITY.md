# Security

Report vulnerabilities privately through the repository maintainer's private reporting channel. Include a minimal synthetic reproduction; never include credentials, household data, real device IDs or private infrastructure details. If private reporting is unavailable, contact the maintainer through a previously established private channel.

Use a separate local HA runtime, restrictive file permissions, authenticated TLS MQTT, and least-privilege accounts. Do not expose the reference dashboard or broker to the Internet. Rotate any credentials suspected of exposure. Keep dependencies and container images reviewed and updated. Review [privacy](docs/privacy.md) and [operations](docs/operations.md).

This is home automation, not a medical or safety-critical control system.
